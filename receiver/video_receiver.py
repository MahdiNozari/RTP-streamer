import sys 
import gi
import threading

gi.require_version("Gst", "1.0")

from gi.repository import Gst, GLib

LISTEN_ADDRESS = "0.0.0.0"
LISTEN_PORT = "5004"

PAYLOAD_TYPE = 96
CLOCK_RATE = 90000

SUPPORTED_LATENCIES = (20, 50, 100, 200, 500)
JITTER_BUFFER_LATENCY = 200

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
    96: "rtph264depay ! h264parse ! avdec_h264 ! videoconvert",
    98: "rtpvp8depay ! vp8dec ! videoconvert",
}

CODEC_NAME = {96: "H.264", 98: "VP8"}

if len(sys.argv) > 1 :
    value = int(sys.argv[1])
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

    udpsrc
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
    
    input-selector
        name=vsel !
    videoconvert !
    autovideosink sync=true

"""

def on_message(bus, message, context):
    message_type = message.type
    loop = context["loop"]

    if message_type == Gst.MessageType.ERROR:
        error, debug = message.parse_error()

        print(f"\nGStreamer Error : {error}")
        print(f"Debug : {debug}")

        context["exit_code"] = 1

        loop.quit()
    
    elif message_type == Gst.MessageType.EOS:
        print("\nEnd of stream")

        loop.quit()

def change_latency(jitter, value):
    jitter.set_property("latency", value)
    print(f"\nJitter Buffer Latency changed to {jitter.get_property('latency')} ms")
    return GLib.SOURCE_REMOVE

def latency_input_worker(jitter, loop):
    while True:
        try:
            command = input("\nEnter Latency (20/50/100/200/500 ms) or 'q': ").strip().lower()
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

        GLib.idle_add(change_latency, jitter, value)


def print_stats(context):
    jb = context["jitterbuffer"]
    if jb is None:
        return True

    stats = jb.get_property("stats")

    pushed = stats.get_value("num-pushed")
    lost = stats.get_value("num-lost")
    late = stats.get_value("num-late")
    avg_jitter_ms = stats.get_value("avg-jitter") / 1_000_000

    print(
        f"[Buffer] pushed={pushed} lost={lost} "
        f"late={late} jitter={avg_jitter_ms:.2f} ms"
    )
    return True


def on_new_jitterbuffer(rtpbin, jitterbuffer, session, ssrc, context):
    context["jitterbuffer"] = jitterbuffer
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
        sel_pad = context["sel_pads"].get(pt)
        if sel_pad is not None:
            context["vsel"].set_property("active-pad", sel_pad)
        print(f"\nIncoming codec: {CODEC_NAME[pt]} (PT={pt})")
    return Gst.PadProbeReturn.OK


def switch_branch(context, pad, pt):
    pipeline = context["pipeline"]
    vsel = context["vsel"]

    branch = Gst.parse_bin_from_description(BRANCH_BY_PT[pt], True)
    pipeline.add(branch)

    sel_pad = vsel.get_request_pad("sink_%u")
    if branch.get_static_pad("src").link(sel_pad) != Gst.PadLinkReturn.OK:
        print("\nLink failed: branch -> selector")
        return

    branch.sync_state_with_parent()

    result = pad.link(branch.get_static_pad("sink"))
    if result != Gst.PadLinkReturn.OK:
        print(f"\nLink failed: {result}")
        return

    context["sel_pads"][pt] = sel_pad
    pad.add_probe(Gst.PadProbeType.BUFFER, on_buffer_seen, (context, pt))


def on_pad_added(rtpbin, pad, context):
    name = pad.get_name()
    if not name.startswith("recv_rtp_src_"):
        return

    pt = int(name.split("_")[-1])
    if pt not in BRANCH_BY_PT:
        return

    switch_branch(context, pad, pt)


def main():
    print("Starting Video Receiver...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    
    except GLib.Error as error:
        print(f"Pipeline creation failed: {error}")
        return 1
    
    context = {
        "loop": GLib.MainLoop(),
        "exit_code": 0,
        "jitterbuffer": None,
        "pipeline": pipeline,
        "active_pt": None,
    }

    loop = context["loop"]

    bus = pipeline.get_bus()

    bus.add_signal_watch()

    bus.connect("message", on_message, context)

    jitter = pipeline.get_by_name("rtpbin")
    
    vsel = pipeline.get_by_name("vsel")
    if vsel is None:
        print("Failed to find video selector")
        return 1
    context["vsel"] = vsel
    context["sel_pads"] = {}
    
    if jitter is None:
        print("Failed to find rtpbin")
        return 1

    jitter.connect("new-jitterbuffer", on_new_jitterbuffer, context)
    jitter.connect("request-pt-map", on_request_pt_map)
    jitter.connect("pad-added", on_pad_added, context)
    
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

        print(f"Jitter Buffer Latency: "f"{JITTER_BUFFER_LATENCY} ms")

        print("Waiting for RTP packets...")
        print("Press Ctrl+C to stop.")
        

        GLib.timeout_add_seconds(5, print_stats, context)

        threading.Thread(
            target=latency_input_worker,
            args=(jitter, loop),
            daemon=True
        ).start()

        loop.run()
    
    except KeyboardInterrupt:
        print("\nStopping Video Receiver...")

    finally:
        pipeline.set_state(Gst.State.NULL)

        bus.remove_signal_watch()
    
    print("Video Receiver stopped")

    return context["exit_code"]

if __name__ == "__main__" : 
    sys.exit(main())