import csv
import threading
import time
import tkinter as tk
from tkinter import ttk

import gi
import psutil

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

Gst.init(None)

LATENCIES = (20, 50, 100, 200, 500)
LISTEN = "0.0.0.0"


class Receiver:
    """Generic RTP receiver: rtpbin + one decoding branch per payload type."""

    def __init__(self, name, rtp_port, rtcp_in, rtcp_out, caps_by_pt,
                 branch_by_pt, codec_name, sink_description, latency, csv_file):
        self.name = name
        self.rtp_port = rtp_port
        self.rtcp_in = rtcp_in
        self.rtcp_out = rtcp_out
        self.caps_by_pt = caps_by_pt
        self.branch_by_pt = branch_by_pt
        self.codec_name = codec_name
        self.sink_description = sink_description
        self.latency = latency
        self.csv_file_name = csv_file

        self.pipeline = None
        self.reset_state()
        self.stats = {}

    def reset_state(self):
        self.rtpbin = None
        self.funnel = None
        self.jbs = {}
        self.ssrc_by_pt = {}
        self.active_pt = None
        self.branches = {}
        self.udp_packets = 0
        self.last = None
        self.csv_handle = None
        self.csv_writer = None
        self.start_time = 0.0

    def start(self):
        if self.pipeline is not None:
            return

        self.reset_state()
        self.pipeline = Gst.parse_launch(f"""
            rtpbin name=rtpbin latency={self.latency} do-lost=true drop-on-latency=true
            udpsrc name=rtp_src address={LISTEN} port={self.rtp_port}
              caps="application/x-rtp,media=(string){self.name}" !
            rtpbin.recv_rtp_sink_0
            udpsrc address={LISTEN} port={self.rtcp_in} caps="application/x-rtcp" !
            rtpbin.recv_rtcp_sink_0
            rtpbin.send_rtcp_src_0 !
            udpsink host=127.0.0.1 port={self.rtcp_out} sync=false async=false
            funnel name=fun ! {self.sink_description}
        """)

        self.rtpbin = self.pipeline.get_by_name("rtpbin")
        self.funnel = self.pipeline.get_by_name("fun")
        rtp_src = self.pipeline.get_by_name("rtp_src")

        rtp_src.get_static_pad("src").add_probe(
            Gst.PadProbeType.BUFFER, self._count_udp
        )

        self.rtpbin.connect("new-jitterbuffer", self._on_new_jb)
        self.rtpbin.connect("request-pt-map", self._on_pt_map)
        self.rtpbin.connect("pad-added", self._on_pad_added)

        self.csv_handle = open(self.csv_file_name, "w", newline="")
        self.csv_writer = csv.writer(self.csv_handle)
        self.csv_writer.writerow([
            "time_s", "codec", "pushed", "lost", "late", "jitter_ms",
            "packet_rate", "loss_percent", "cpu_percent", "buffer_ms",
            "udp_packets",
        ])
        self.start_time = time.time()
        psutil.cpu_percent(interval=None)

        self.pipeline.set_state(Gst.State.PLAYING)

    def stop(self):
        if self.pipeline is None:
            return
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline = None
        if self.csv_handle:
            self.csv_handle.close()
            self.csv_handle = None

    def set_latency(self, value):
        self.latency = value
        if self.rtpbin is not None:
            self.rtpbin.set_property("latency", value)

    # ---- callbacks (GStreamer threads) ----
    def _count_udp(self, pad, info):
        self.udp_packets += 1
        return Gst.PadProbeReturn.OK

    def _on_new_jb(self, rtpbin, jb, session, ssrc):
        self.jbs[ssrc] = jb

    def _on_pt_map(self, rtpbin, session, pt):
        caps = self.caps_by_pt.get(pt)
        return Gst.Caps.from_string(caps) if caps else None

    def _on_buffer_seen(self, pad, info, pt):
        self.active_pt = pt
        return Gst.PadProbeReturn.OK

    def _on_pad_added(self, rtpbin, pad):
        name = pad.get_name()
        if not name.startswith("recv_rtp_src_"):
            return

        parts = name.split("_")
        pt = int(parts[-1])
        ssrc = int(parts[-2])
        if pt not in self.branch_by_pt:
            return

        self.ssrc_by_pt[pt] = ssrc
        probe = Gst.PadProbeType.BUFFER | Gst.PadProbeType.BUFFER_LIST

        if pt in self.branches:
            sink = self.branches[pt].get_static_pad("sink")
            peer = sink.get_peer()
            if peer is not None:
                peer.unlink(sink)
            pad.link(sink)
            pad.add_probe(probe, self._on_buffer_seen, pt)
            return

        branch = Gst.parse_bin_from_description(self.branch_by_pt[pt], True)
        self.pipeline.add(branch)

        fun_pad = self.funnel.request_pad_simple("sink_%u")
        branch.get_static_pad("src").link(fun_pad)
        branch.sync_state_with_parent()
        pad.link(branch.get_static_pad("sink"))

        self.branches[pt] = branch
        pad.add_probe(probe, self._on_buffer_seen, pt)

    # ---- metrics (call on the GLib thread) ----
    def sample(self):
        if self.pipeline is None or self.active_pt is None:
            return None

        jb = self.jbs.get(self.ssrc_by_pt.get(self.active_pt))
        if jb is None:
            return None

        s = jb.get_property("stats")
        pushed = s.get_value("num-pushed")
        lost = s.get_value("num-lost")
        late = s.get_value("num-late")
        jitter = s.get_value("avg-jitter") / 1_000_000
        now = time.time()

        rate = loss = 0.0
        if self.last is not None and self.last["jb"] is jb:
            dt = now - self.last["time"]
            d_pushed = pushed - self.last["pushed"]
            d_lost = lost - self.last["lost"]
            rate = d_pushed / dt if dt > 0 else 0.0
            total = d_pushed + d_lost
            loss = d_lost / total * 100 if total > 0 else 0.0

        self.last = {"time": now, "pushed": pushed, "lost": lost, "jb": jb}

        result = {
            "codec": self.codec_name.get(self.active_pt, "-"),
            "pushed": pushed, "lost": lost, "late": late,
            "jitter": jitter, "rate": rate, "loss": loss,
            "cpu": psutil.cpu_percent(interval=None),
            "latency": self.rtpbin.get_property("latency"),
            "udp": self.udp_packets,
        }

        if self.csv_writer:
            self.csv_writer.writerow([
                f"{now - self.start_time:.1f}", result["codec"], pushed, lost,
                late, f"{jitter:.3f}", f"{rate:.1f}", f"{loss:.2f}",
                f"{result['cpu']:.1f}", result["latency"], self.udp_packets,
            ])
            self.csv_handle.flush()

        return result


def make_video_receiver(latency):
    return Receiver(
        name="video", rtp_port=5004, rtcp_in=5005, rtcp_out=5007,
        caps_by_pt={
            96: "application/x-rtp,media=(string)video,encoding-name=(string)H264,"
                "payload=(int)96,clock-rate=(int)90000",
            98: "application/x-rtp,media=(string)video,encoding-name=(string)VP8,"
                "payload=(int)98,clock-rate=(int)90000",
        },
        branch_by_pt={
            96: "queue max-size-buffers=2000 max-size-bytes=0 max-size-time=0 ! "
                "rtph264depay ! h264parse ! avdec_h264 ! videoconvert ! "
                "capsfilter caps=video/x-raw,format=I420",
            98: "queue max-size-buffers=2000 max-size-bytes=0 max-size-time=0 ! "
                "rtpvp8depay ! vp8dec ! videoconvert ! "
                "capsfilter caps=video/x-raw,format=I420",
        },
        codec_name={96: "H.264", 98: "VP8"},
        sink_description="videoconvert ! videoscale ! autovideosink sync=false",
        latency=latency, csv_file="video_metrics.csv",
    )


def make_audio_receiver(latency):
    return Receiver(
        name="audio", rtp_port=5006, rtcp_in=5009, rtcp_out=5011,
        caps_by_pt={
            97: "application/x-rtp,media=(string)audio,encoding-name=(string)OPUS,"
                "payload=(int)97,clock-rate=(int)48000,encoding-params=(string)2",
            0: "application/x-rtp,media=(string)audio,encoding-name=(string)PCMU,"
               "payload=(int)0,clock-rate=(int)8000",
        },
        branch_by_pt={
            97: "rtpopusdepay ! opusdec ! audioconvert ! audioresample ! "
                "capsfilter caps=audio/x-raw,rate=48000,channels=2",
            0: "rtppcmudepay ! mulawdec ! audioconvert ! audioresample ! "
               "capsfilter caps=audio/x-raw,rate=48000,channels=2",
        },
        codec_name={97: "Opus", 0: "PCMU"},
        sink_description="audioconvert ! audioresample ! autoaudiosink sync=true",
        latency=latency, csv_file="audio_metrics.csv",
    )


class ReceiverApp:
    COLUMNS = ("codec", "pushed", "lost", "late", "jitter", "rate",
               "loss", "cpu", "latency")

    def __init__(self, root):
        self.root = root
        root.title("RTP Receiver")

        self.video = make_video_receiver(200)
        self.audio = make_audio_receiver(200)

        self.loop = GLib.MainLoop()
        threading.Thread(target=self.loop.run, daemon=True).start()

        self.tables = {}
        self._build()
        self.root.after(2000, self._refresh)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _call(self, func, *args):
        def wrapper():
            func(*args)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(wrapper)

    def _build(self):
        top = ttk.Frame(self.root)
        top.pack(padx=10, pady=8, fill="x")

        ttk.Label(top, text="Jitter buffer (ms)").pack(side="left")
        self.latency_var = tk.StringVar(value="200")
        box = ttk.Combobox(top, textvariable=self.latency_var, state="readonly",
                           values=[str(v) for v in LATENCIES], width=6)
        box.pack(side="left", padx=6)
        box.bind("<<ComboboxSelected>>", self._on_latency)

        ttk.Button(top, text="Start", command=self.start).pack(side="left", padx=5)
        ttk.Button(top, text="Stop", command=self.stop).pack(side="left", padx=5)

        for title, key in (("Video", "video"), ("Audio", "audio")):
            frame = ttk.LabelFrame(self.root, text=title)
            frame.pack(padx=10, pady=6, fill="x")
            labels = {}
            for i, column in enumerate(self.COLUMNS):
                ttk.Label(frame, text=column, font=("", 9, "bold")).grid(
                    row=0, column=i, padx=8)
                labels[column] = ttk.Label(frame, text="-")
                labels[column].grid(row=1, column=i, padx=8)
            self.tables[key] = labels

    def _on_latency(self, event=None):
        value = int(self.latency_var.get())
        self._call(self.video.set_latency, value)
        self._call(self.audio.set_latency, value)

    def start(self):
        value = int(self.latency_var.get())
        self.video.latency = value
        self.audio.latency = value
        self._call(self.video.start)
        self._call(self.audio.start)

    def stop(self):
        self._call(self.video.stop)
        self._call(self.audio.stop)

    def _refresh(self):
        # sample on the GLib thread, show on the Tk thread
        for key, receiver in (("video", self.video), ("audio", self.audio)):
            self._call(self._sample_and_show, key, receiver)
        self.root.after(2000, self._refresh)

    def _sample_and_show(self, key, receiver):
        data = receiver.sample()
        if data is None:
            return
        self.root.after(0, self._show, key, data)

    def _show(self, key, data):
        fmt = {
            "jitter": f"{data['jitter']:.2f} ms",
            "rate": f"{data['rate']:.0f} pkt/s",
            "loss": f"{data['loss']:.1f}%",
            "cpu": f"{data['cpu']:.0f}%",
            "latency": f"{data['latency']} ms",
        }
        for column in self.COLUMNS:
            self.tables[key][column].config(text=fmt.get(column, data[column]))

    def on_close(self):
        self.video.stop()
        self.audio.stop()
        self.loop.quit()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    ReceiverApp(root)
    root.mainloop()