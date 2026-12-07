import sys
import csv
import time
import threading

import gi
import psutil

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

LISTEN_ADDRESS = "0.0.0.0"
LISTEN_PORT = 5004

PAYLOAD_TYPE = 96
CLOCK_RATE = 90000

SUPPORTED_LATENCIES = (20, 50, 100, 200, 500)
JITTER_BUFFER_LATENCY = 200

VIDEO_SINK_SYNC = "false"

METRICS_FILE = "video_metrics.csv"
METRICS_INTERVAL = 2

CAPS_BY_PT = {
    96: (
        "application/x-rtp,media=(string)video,"
        "encoding-name=(string)H264,payload=(int)96,"
        "clock-rate=(int)90000"
    ),
    98: (
        "application/x-rtp,media=(string)video,"
        "encoding-name=(string)VP8,payload=(int)98,"
        "clock-rate=(int)90000"
    ),
}

BRANCH_BY_PT = {
    96: (
        "queue name=q_in_96 max-size-buffers=2000 "
        "max-size-bytes=0 max-size-time=0 ! "
        "rtph264depay ! h264parse ! avdec_h264 ! "
        "videoconvert ! capsfilter caps=video/x-raw,format=I420"
    ),
    98: (
        "queue name=q_in_98 max-size-buffers=2000 "
        "max-size-bytes=0 max-size-time=0 ! "
        "rtpvp8depay ! vp8dec ! "
        "videoconvert ! capsfilter caps=video/x-raw,format=I420"
    ),
}

CODEC_NAME = {96: "H.264", 98: "VP8"}

if len(sys.argv) > 1:
    try:
        value = int(sys.argv[1])
    except ValueError:
        value = None

    if value in SUPPORTED_LATENCIES:
        JITTER_BUFFER_LATENCY = value
    else:
        print("Supported latencies: 20, 50, 100, 200, 500")
        sys.exit(1)


Gst.init(None)

pipeline_description = f"""
    rtpbin
        name=rtpbin
        latency={JITTER_BUFFER_LATENCY}
        do-lost=true
        drop-on-latency=true

    udpsrc
        name=rtp_src
        address={LISTEN_ADDRESS}
        port={LISTEN_PORT}
        caps="application/x-rtp,media=(string)video" !
    rtpbin.recv_rtp_sink_0

    udpsrc
        address={LISTEN_ADDRESS}
        port=5005
        caps="application/x-rtcp" !
    rtpbin.recv_rtcp_sink_0

    rtpbin.send_rtcp_src_0 !
    udpsink
        host=127.0.0.1
        port=5007
        sync=false
        async=false

    funnel
        name=vfun !
    videoconvert !
    videoscale !
    autovideosink sync={VIDEO_SINK_SYNC}
"""


def on_message(bus, message, context):
    message_type = message.type
    loop = context["loop"]

    if message_type == Gst.MessageType.ERROR:
        error, debug = message.parse_error()

        if "Output window was closed" in str(error):
            print("\nVideo window closed.")
        else:
            print(f"\nGStreamer Error : {error}")
            print(f"Debug : {debug}")
            context["exit_code"] = 1

        loop.quit()

    elif message_type == Gst.MessageType.EOS:
        print("\nEnd of stream")
        loop.quit()


def change_latency(rtpbin, value):
    rtpbin.set_property("latency", value)
    print(
        f"\nJitter Buffer Latency changed to "
        f"{rtpbin.get_property('latency')} ms"
    )
    return GLib.SOURCE_REMOVE


def latency_input_worker(rtpbin, loop):
    while True:
        try:
            command = input(
                "\nEnter Latency (20/50/100/200/500 ms) or 'q': "
            ).strip().lower()
        except EOFError:
            GLib.idle_add(loop.quit)
            break

        if command == "q":
            GLib.idle_add(loop.quit)
            break

        try:
            value = int(command)
        except ValueError:
            print("Invalid input.")
            continue

        if value not in SUPPORTED_LATENCIES:
            print("Supported: 20, 50, 100, 200, 500")
            continue

        GLib.idle_add(change_latency, rtpbin, value)


def current_jitterbuffer(context):
    ssrc = context["ssrc_by_pt"].get(context["active_pt"])
    jb = context["jbs"].get(ssrc)
    if jb is None:
        jb = context["jitterbuffer"]
    return jb


def queue_level(context):
    pt = context["active_pt"]
    if pt is None:
        return 0
    q = context["pipeline"].get_by_name(f"q_in_{pt}")
    if q is None:
        return 0
    return q.get_property("current-level-buffers")


def print_stats(context):
    jb = current_jitterbuffer(context)
    if jb is None:
        return True

    stats = jb.get_property("stats")

    pushed = stats.get_value("num-pushed")
    lost = stats.get_value("num-lost")
    late = stats.get_value("num-late")
    avg_jitter_ms = stats.get_value("avg-jitter") / 1_000_000
    udp_packets = context["udp_packets"]

    now = time.time()
    last = context["last_sample"]

    udp_rate = 0.0
    if last is None or last["jb"] is not jb:
        packet_rate = 0.0
        loss_rate = 0.0
    else:
        dt = now - last["time"]
        d_pushed = pushed - last["pushed"]
        d_lost = lost - last["lost"]
        packet_rate = d_pushed / dt
        total = d_pushed + d_lost
        loss_rate = (d_lost / total * 100) if total > 0 else 0.0
        udp_rate = (udp_packets - last["udp"]) / dt

    cpu = psutil.cpu_percent(interval=None)
    codec = CODEC_NAME.get(context["active_pt"], "-")
    q_level = queue_level(context)

    context["last_sample"] = {
        "time": now, "pushed": pushed, "lost": lost,
        "udp": udp_packets, "jb": jb,
    }

    print(
        f"[Buffer] codec={codec} pushed={pushed} lost={lost} late={late} "
        f"jitter={avg_jitter_ms:.2f} ms rate={packet_rate:.0f} pkt/s "
        f"loss={loss_rate:.1f}% cpu={cpu:.0f}% "
        f"| udp_in={udp_packets} ({udp_rate:.0f}/s) q={q_level}"
    )

    context["csv_writer"].writerow([
        f"{now - context['start_time']:.1f}", codec, pushed, lost, late,
        f"{avg_jitter_ms:.3f}", f"{packet_rate:.1f}", f"{loss_rate:.2f}",
        f"{cpu:.1f}", context["rtpbin"].get_property("latency"),
        udp_packets, q_level,
    ])
    context["csv_file"].flush()
    return True


def on_new_jitterbuffer(rtpbin, jitterbuffer, session, ssrc, context):
    context["jitterbuffer"] = jitterbuffer
    context["jbs"][ssrc] = jitterbuffer
    print(f"\nJitter buffer created (session={session}, ssrc={ssrc})")


def on_request_pt_map(rtpbin, session, pt):
    caps = CAPS_BY_PT.get(pt)
    if caps is None:
        print(f"\nUnknown payload type: {pt}")
        return None
    return Gst.Caps.from_string(caps)


def on_buffer_seen(pad, info, data):
    context, pt = data
    if context.get("active_pt") != pt:
        context["active_pt"] = pt
        print(f"\nIncoming codec: {CODEC_NAME[pt]} (PT={pt})")
    return Gst.PadProbeReturn.OK


def switch_branch(context, pad, pt):
    pipeline = context["pipeline"]
    vfun = context["vfun"]

    probe_types = Gst.PadProbeType.BUFFER | Gst.PadProbeType.BUFFER_LIST

    # branch for this PT already exists: only attach the new rtpbin pad
    if pt in context["branches"]:
        branch = context["branches"][pt]
        sink = branch.get_static_pad("sink")

        peer = sink.get_peer()
        if peer is not None:
            peer.unlink(sink)

        if pad.link(sink) != Gst.PadLinkReturn.OK:
            print(f"\nRelink failed for PT={pt}")
            return

        pad.add_probe(probe_types, on_buffer_seen, (context, pt))
        print(f"\nRelinked existing branch for PT={pt}")
        return

    branch = Gst.parse_bin_from_description(BRANCH_BY_PT[pt], True)
    pipeline.add(branch)

    fun_pad = vfun.request_pad_simple("sink_%u")
    result = branch.get_static_pad("src").link(fun_pad)
    if result != Gst.PadLinkReturn.OK:
        print(f"\nLink failed: branch -> funnel ({result})")
        return

    branch.sync_state_with_parent()

    result = pad.link(branch.get_static_pad("sink"))
    if result != Gst.PadLinkReturn.OK:
        print(f"\nLink failed: rtpbin -> branch ({result})")
        return

    context["branches"][pt] = branch
    pad.add_probe(probe_types, on_buffer_seen, (context, pt))


def on_pad_added(rtpbin, pad, context):
    name = pad.get_name()
    if not name.startswith("recv_rtp_src_"):
        return

    # name: recv_rtp_src_<session>_<ssrc>_<pt>
    parts = name.split("_")
    pt = int(parts[-1])
    ssrc = int(parts[-2])

    if pt not in BRANCH_BY_PT:
        return

    context["ssrc_by_pt"][pt] = ssrc
    switch_branch(context, pad, pt)


def main():
    print("Starting Video Receiver...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    except GLib.Error as error:
        print(f"Pipeline creation failed: {error}")
        return 1

    rtpbin = pipeline.get_by_name("rtpbin")
    vfun = pipeline.get_by_name("vfun")
    rtp_src = pipeline.get_by_name("rtp_src")

    if rtpbin is None or vfun is None or rtp_src is None:
        print("Failed to find rtpbin, funnel or rtp_src.")
        return 1

    context = {
        "loop": GLib.MainLoop(),
        "exit_code": 0,
        "pipeline": pipeline,
        "rtpbin": rtpbin,
        "vfun": vfun,
        "jitterbuffer": None,
        "jbs": {},
        "ssrc_by_pt": {},
        "active_pt": None,
        "branches": {},
        "udp_packets": 0,
        "last_sample": None,
        "start_time": time.time(),
    }

    def count_udp(pad, info):
        context["udp_packets"] += 1
        return Gst.PadProbeReturn.OK

    rtp_src.get_static_pad("src").add_probe(
        Gst.PadProbeType.BUFFER, count_udp
    )

    csv_file = open(METRICS_FILE, "w", newline="")
    csv_writer = csv.writer(csv_file)
    csv_writer.writerow([
        "time_s", "codec", "pushed", "lost", "late", "jitter_ms",
        "packet_rate", "loss_percent", "cpu_percent", "buffer_ms",
        "udp_packets", "queue_level",
    ])
    context["csv_file"] = csv_file
    context["csv_writer"] = csv_writer

    psutil.cpu_percent(interval=None)

    loop = context["loop"]

    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message, context)

    rtpbin.connect("new-jitterbuffer", on_new_jitterbuffer, context)
    rtpbin.connect("request-pt-map", on_request_pt_map)
    rtpbin.connect("pad-added", on_pad_added, context)

    try:
        result = pipeline.set_state(Gst.State.PLAYING)

        if result == Gst.StateChangeReturn.FAILURE:
            print("Failed to start pipeline")
            context["exit_code"] = 1
            return context["exit_code"]

        print("Video Receiver is running")

        print(f"Listening Address : {LISTEN_ADDRESS}")
        print(f"Listening Port: {LISTEN_PORT}")

        print(f"Payload Type: {PAYLOAD_TYPE}")
        print(f"Clock Rate: {CLOCK_RATE}")

        print(f"Jitter Buffer Latency: {JITTER_BUFFER_LATENCY} ms")
        print(f"Video sink sync: {VIDEO_SINK_SYNC}")

        print("Waiting for RTP packets...")
        print("Press Ctrl+C to stop.")

        GLib.timeout_add_seconds(METRICS_INTERVAL, print_stats, context)

        threading.Thread(
            target=latency_input_worker,
            args=(rtpbin, loop),
            daemon=True
        ).start()

        loop.run()

    except KeyboardInterrupt:
        print("\nStopping Video Receiver...")

    finally:
        pipeline.set_state(Gst.State.NULL)
        bus.remove_signal_watch()
        csv_file.close()

    print("Video Receiver stopped")

    return context["exit_code"]


if __name__ == "__main__":
    sys.exit(main())