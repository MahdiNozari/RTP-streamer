import json
import threading
import time
import tkinter as tk
from tkinter import ttk

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gst, GLib, GstVideo

Gst.init(None)

DEST = "127.0.0.1"
EPOCH_FILE = "/tmp/rtp_epoch.json"

VIDEO_DEVICE = "/dev/video0"
CAMERA = (1280, 720, 30)

VIDEO_MODES = {
    "640x480@15": (640, 480, 15),
    "640x480@30": (640, 480, 30),
    "1280x720@15": (1280, 720, 15),
    "1280x720@30": (1280, 720, 30),
}
VIDEO_BITRATES = (500, 1000, 2000, 4000)
AUDIO_BITRATES = (32, 64, 128)


def mark_epoch(pipeline, key):
    """Write the wall-clock time of pipeline running-time zero."""
    pipeline.get_state(5 * Gst.SECOND)
    clock = pipeline.get_clock()
    if clock is None:
        return
    running = clock.get_time() - pipeline.get_base_time()
    epoch = time.time() - running / 1e9

    try:
        with open(EPOCH_FILE) as handle:
            data = json.load(handle)
    except Exception:
        data = {}
    data[key] = epoch
    with open(EPOCH_FILE, "w") as handle:
        json.dump(data, handle)


# ---------------------------------------------------------------- video
class VideoSender:
    H264_PT = 96
    VP8_PT = 98

    def __init__(self):
        self.pipeline = None
        self.codec = "h264"
        self.bitrate = 1000
        self.mode = (1280, 720, 30)

    def _description(self):
        w, h, f = self.mode
        cw, ch, cf = CAMERA
        return f"""
            rtpbin name=rtpbin
            v4l2src device={VIDEO_DEVICE} !
            image/jpeg,width={cw},height={ch},framerate={cf}/1 !
            jpegdec ! videoconvert ! videoscale ! videorate !
            capsfilter name=output_caps
              caps="video/x-raw,format=I420,width={w},height={h},framerate={f}/1" !
            tee name=split

            split. ! queue name=q_h264 leaky=downstream max-size-buffers=5
              max-size-time=0 max-size-bytes=0 !
            valve name=valve_h264 drop={'false' if self.codec == 'h264' else 'true'} !
            x264enc name=video_encoder tune=zerolatency bitrate={self.bitrate}
              speed-preset=ultrafast key-int-max=30 !
            h264parse ! rtph264pay name=pay_h264 pt={self.H264_PT}
              config-interval=1 timestamp-offset=0 !
            fun.

            split. ! queue name=q_vp8 leaky=downstream max-size-buffers=5
              max-size-time=0 max-size-bytes=0 !
            valve name=valve_vp8 drop={'false' if self.codec == 'vp8' else 'true'} !
            vp8enc name=vp8_encoder deadline=1 cpu-used=8
              target-bitrate={self.bitrate * 1000} keyframe-max-dist=30 !
            rtpvp8pay name=pay_vp8 pt={self.VP8_PT} timestamp-offset=0 !
            fun.

            funnel name=fun ! rtpbin.send_rtp_sink_0
            rtpbin.send_rtp_src_0 ! udpsink host={DEST} port=5004 sync=false async=false
            rtpbin.send_rtcp_src_0 ! udpsink host={DEST} port=5005 sync=false async=false
            udpsrc port=5007 ! rtpbin.recv_rtcp_sink_0
        """

    def start(self):
        if self.pipeline is not None:
            return
        self.pipeline = Gst.parse_launch(self._description())
        self.pipeline.set_state(Gst.State.PLAYING)
        mark_epoch(self.pipeline, "video")

    def stop(self):
        if self.pipeline is None:
            return
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline = None

    def _get(self, name):
        return self.pipeline.get_by_name(name) if self.pipeline else None

    def set_bitrate(self, kbps):
        self.bitrate = kbps
        if not self.pipeline:
            return
        self._get("video_encoder").set_property("bitrate", kbps)
        self._get("vp8_encoder").set_property("target-bitrate", kbps * 1000)

    def set_mode(self, key):
        self.mode = VIDEO_MODES[key]
        if not self.pipeline:
            return
        w, h, f = self.mode
        caps = Gst.Caps.from_string(
            f"video/x-raw,format=I420,width={w},height={h},framerate={f}/1"
        )
        self._get("output_caps").set_property("caps", caps)

    def set_codec(self, codec):
        if codec == self.codec:
            return
        old = self.codec
        self.codec = codec
        if not self.pipeline:
            return
        self._get(f"valve_{codec}").set_property("drop", False)
        self._get(f"valve_{old}").set_property("drop", True)
        GLib.timeout_add(100, self._force_keyframe)

    def _force_keyframe(self):
        enc = self._get("video_encoder" if self.codec == "h264" else "vp8_encoder")
        if enc is not None:
            event = GstVideo.video_event_new_upstream_force_key_unit(
                Gst.CLOCK_TIME_NONE, True, 0
            )
            enc.get_static_pad("src").send_event(event)
        return GLib.SOURCE_REMOVE


# ---------------------------------------------------------------- audio
class AudioSender:
    OPUS_PT = 97
    PCMU_PT = 0

    def __init__(self):
        self.pipeline = None
        self.codec = "opus"
        self.bitrate = 64

    def _description(self):
        return f"""
            rtpbin name=rtpbin
            pulsesrc ! audioconvert ! audioresample !
            audio/x-raw,rate=48000,channels=2 !
            tee name=asplit

            asplit. ! queue name=q_opus leaky=downstream max-size-buffers=10
              max-size-time=0 max-size-bytes=0 !
            valve name=valve_opus drop={'false' if self.codec == 'opus' else 'true'} !
            audioconvert ! audioresample !
            opusenc name=audio_encoder bitrate={self.bitrate * 1000} frame-size=20 !
            rtpopuspay name=pay_opus pt={self.OPUS_PT} timestamp-offset=0 !
            afun.

            asplit. ! queue name=q_pcmu leaky=downstream max-size-buffers=10
              max-size-time=0 max-size-bytes=0 !
            valve name=valve_pcmu drop={'false' if self.codec == 'pcmu' else 'true'} !
            audioconvert ! audioresample !
            audio/x-raw,rate=8000,channels=1 !
            mulawenc ! rtppcmupay name=pay_pcmu pt={self.PCMU_PT}
              timestamp-offset=0 !
            afun.

            funnel name=afun ! rtpbin.send_rtp_sink_0
            rtpbin.send_rtp_src_0 ! udpsink host={DEST} port=5006 sync=false async=false
            rtpbin.send_rtcp_src_0 ! udpsink host={DEST} port=5009 sync=false async=false
            udpsrc port=5011 ! rtpbin.recv_rtcp_sink_0
        """

    def start(self):
        if self.pipeline is not None:
            return
        self.pipeline = Gst.parse_launch(self._description())
        self.pipeline.set_state(Gst.State.PLAYING)
        mark_epoch(self.pipeline, "audio")

    def stop(self):
        if self.pipeline is None:
            return
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline = None

    def set_bitrate(self, kbps):
        self.bitrate = kbps
        if self.pipeline:
            self.pipeline.get_by_name("audio_encoder").set_property(
                "bitrate", kbps * 1000
            )

    def set_codec(self, codec):
        if codec == self.codec:
            return
        old = self.codec
        self.codec = codec
        if not self.pipeline:
            return
        self.pipeline.get_by_name(f"valve_{codec}").set_property("drop", False)
        self.pipeline.get_by_name(f"valve_{old}").set_property("drop", True)


# ------------------------------------------------------------------- UI
class SenderApp:
    def __init__(self, root):
        self.root = root
        root.title("RTP Sender")

        self.video = VideoSender()
        self.audio = AudioSender()

        self.loop = GLib.MainLoop()
        threading.Thread(target=self.loop.run, daemon=True).start()

        self.status = tk.StringVar(value="Stopped")
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _call(self, func, *args):
        """Run a pipeline operation on the GLib thread."""
        def wrapper():
            try:
                func(*args)
            except Exception as error:
                self.root.after(0, self.status.set, f"Error: {error}")
            return GLib.SOURCE_REMOVE
        GLib.idle_add(wrapper)

    def _combo(self, parent, label, values, default, row, callback):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2)
        var = tk.StringVar(value=str(default))
        box = ttk.Combobox(parent, textvariable=var,
                           values=[str(v) for v in values],
                           state="readonly", width=14)
        box.grid(row=row, column=1, padx=6, pady=2)
        box.bind("<<ComboboxSelected>>", lambda e: callback(var.get()))
        return var

    def _build(self):
        pad = {"padx": 10, "pady": 8}

        vf = ttk.LabelFrame(self.root, text="Video")
        vf.grid(row=0, column=0, sticky="nsew", **pad)
        self._combo(vf, "Codec", ("h264", "vp8"), "h264", 0,
                    lambda v: self._call(self.video.set_codec, v))
        self._combo(vf, "Bitrate (Kbps)", VIDEO_BITRATES, 1000, 1,
                    lambda v: self._call(self.video.set_bitrate, int(v)))
        self._combo(vf, "Mode", list(VIDEO_MODES), "1280x720@30", 2,
                    lambda v: self._call(self.video.set_mode, v))

        af = ttk.LabelFrame(self.root, text="Audio")
        af.grid(row=0, column=1, sticky="nsew", **pad)
        self._combo(af, "Codec", ("opus", "pcmu"), "opus", 0,
                    lambda v: self._call(self.audio.set_codec, v))
        self._combo(af, "Bitrate (Kbps)", AUDIO_BITRATES, 64, 1,
                    lambda v: self._call(self.audio.set_bitrate, int(v)))

        bf = ttk.Frame(self.root)
        bf.grid(row=1, column=0, columnspan=2, **pad)
        ttk.Button(bf, text="Start", command=self.start).pack(side="left", padx=5)
        ttk.Button(bf, text="Stop", command=self.stop).pack(side="left", padx=5)

        ttk.Label(self.root, textvariable=self.status).grid(
            row=2, column=0, columnspan=2, pady=(0, 8))

    def start(self):
        self._call(self.video.start)
        self._call(self.audio.start)
        self.status.set("Running")

    def stop(self):
        self._call(self.video.stop)
        self._call(self.audio.stop)
        self.status.set("Stopped")

    def on_close(self):
        self.video.stop()
        self.audio.stop()
        self.loop.quit()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    SenderApp(root)
    root.mainloop()