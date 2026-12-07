import sys
import threading

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gst, GLib, GstVideo


VIDEO_DEVICE = "/dev/video0"

CAMERA_WIDTH = 1280
CAMERA_HEIGHT = 720
CAMERA_FPS = 30

VIDEO_WIDTH = 1280
VIDEO_HEIGHT = 720
VIDEO_FPS = 30

SUPPORTED_VIDEO_MODES = {
    "640x480@15": (640, 480, 15),
    "640x480@30": (640, 480, 30),
    "1280x720@15": (1280, 720, 15),
    "1280x720@30": (1280, 720, 30),
}

VIDEO_BITRATE = 1000
SUPPORTED_VIDEO_BITRATES = (500, 1000, 2000, 4000)

DESTINATION_HOST = "127.0.0.1"
DESTINATION_PORT = 5004

H264_PT = 96
VP8_PT = 98
CODECS = ("h264", "vp8")


Gst.init(None)

pipeline_description = f"""
    rtpbin
        name=rtpbin

    v4l2src device={VIDEO_DEVICE} !
    image/jpeg,
        width={CAMERA_WIDTH},
        height={CAMERA_HEIGHT},
        framerate={CAMERA_FPS}/1 !
    jpegdec !
    videoconvert !
    videoscale !
    videorate !
    capsfilter
        name=output_caps
        caps="video/x-raw,format=I420,width={VIDEO_WIDTH},height={VIDEO_HEIGHT},framerate={VIDEO_FPS}/1" !
    tee
        name=split

    split. !
    queue
        name=q_h264
        leaky=downstream
        max-size-buffers=5
        max-size-time=0
        max-size-bytes=0 !
    valve
        name=valve_h264
        drop=false !
    x264enc
        name=video_encoder
        tune=zerolatency
        bitrate={VIDEO_BITRATE}
        speed-preset=ultrafast
        key-int-max=30 !
    h264parse !
    rtph264pay
        name=pay_h264
        pt={H264_PT}
        config-interval=1 !
    fun.

    split. !
    queue
        name=q_vp8
        leaky=downstream
        max-size-buffers=5
        max-size-time=0
        max-size-bytes=0 !
    valve
        name=valve_vp8
        drop=true !
    vp8enc
        name=vp8_encoder
        deadline=1
        cpu-used=8
        target-bitrate={VIDEO_BITRATE * 1000}
        keyframe-max-dist=30 !
    rtpvp8pay
        name=pay_vp8
        pt={VP8_PT} !
    fun.

    funnel
        name=fun !
    rtpbin.send_rtp_sink_0

    rtpbin.send_rtp_src_0 !
    udpsink
        host={DESTINATION_HOST}
        port={DESTINATION_PORT}
        sync=false
        async=false

    rtpbin.send_rtcp_src_0 !
    udpsink
        host={DESTINATION_HOST}
        port=5005
        sync=false
        async=false

    udpsrc
        port=5007 !
    rtpbin.recv_rtcp_sink_0
"""


def active_encoder(state):
    if state["codec"] == "h264":
        return state["encoder"]
    return state["vp8_encoder"]


def change_video_bitrate(state, bitrate):
    state["bitrate"] = bitrate
    state["encoder"].set_property("bitrate", bitrate)
    state["vp8_encoder"].set_property("target-bitrate", bitrate * 1000)

    print(f"\nVideo bitrate changed to {bitrate} Kbps")
    return GLib.SOURCE_REMOVE


def print_encoder_caps(state):
    pad = active_encoder(state).get_static_pad("sink")
    caps = pad.get_current_caps()

    if caps is None:
        print("\nEncoder caps: None")
    else:
        s = caps.get_structure(0)
        fps = s.get_fraction("framerate")
        print(
            f"\nEncoder now receiving: "
            f"{s.get_value('width')}x{s.get_value('height')} "
            f"@ {fps.value_numerator} FPS"
        )

    return GLib.SOURCE_REMOVE


def change_video_mode(state, width, height, fps):
    caps = Gst.Caps.from_string(
        f"video/x-raw,"
        f"format=I420,"
        f"width={width},"
        f"height={height},"
        f"framerate={fps}/1"
    )

    if caps is None or not caps.is_fixed():
        print("\nInvalid video caps.")
        return GLib.SOURCE_REMOVE

    state["capsfilter"].set_property("caps", caps)
    GLib.timeout_add(500, print_encoder_caps, state)

    print(f"\nRequested Video Mode: {width}x{height} @ {fps} FPS")
    return GLib.SOURCE_REMOVE


def force_keyframe(encoder):
    event = GstVideo.video_event_new_upstream_force_key_unit(
        Gst.CLOCK_TIME_NONE, True, 0
    )
    src_pad = encoder.get_static_pad("src")
    if not src_pad.send_event(event):
        print("\n(Keyframe request was not accepted by the encoder)")
    return GLib.SOURCE_REMOVE


def change_codec(state, codec):
    if codec == state["codec"]:
        print(f"\nAlready using {codec}.")
        return GLib.SOURCE_REMOVE

    # open the new branch first, then close the old one
    state["valves"][codec].set_property("drop", False)
    state["valves"][state["codec"]].set_property("drop", True)
    state["codec"] = codec

    # ask for a keyframe shortly after frames start reaching the encoder
    GLib.timeout_add(100, force_keyframe, active_encoder(state))

    print(f"\nCodec switched to {codec.upper()}")
    return GLib.SOURCE_REMOVE


def input_worker(state, loop):
    while True:
        try:
            command = input(
                "\nEnter Bitrate (500/1000/2000/4000 Kbps),"
                " Codec (h264, vp8)"
                " or Video Mode (640x480@15, 640x480@30,"
                " 1280x720@15, 1280x720@30)"
                " or 'q' to quit: "
            ).strip().lower()
        except EOFError:
            GLib.idle_add(loop.quit)
            break

        if command == "q":
            print("\nStopping Video Sender...")
            GLib.idle_add(loop.quit)
            break

        if command in CODECS:
            GLib.idle_add(change_codec, state, command)
            continue

        if command in SUPPORTED_VIDEO_MODES:
            width, height, fps = SUPPORTED_VIDEO_MODES[command]
            GLib.idle_add(change_video_mode, state, width, height, fps)
            continue

        try:
            bitrate = int(command)
        except ValueError:
            print("Invalid input.")
            continue

        if bitrate not in SUPPORTED_VIDEO_BITRATES:
            print("Supported Bitrates: 500, 1000, 2000, 4000 Kbps")
            continue

        GLib.idle_add(change_video_bitrate, state, bitrate)


def on_message(bus, message, loop):
    message_type = message.type

    if message_type == Gst.MessageType.ERROR:
        error, debug = message.parse_error()

        print(f"\nGStreamer Error : {error}")
        print(f"Debug : {debug}")

        loop.quit()

    elif message_type == Gst.MessageType.EOS:
        print("\nEnd of stream")
        loop.quit()


def add_counter(pipeline, element_name, counter, key):
    element = pipeline.get_by_name(element_name)
    if element is None:
        return False

    def count(pad, info):
        counter[key] += 1
        return Gst.PadProbeReturn.OK

    element.get_static_pad("src").add_probe(
        Gst.PadProbeType.BUFFER | Gst.PadProbeType.BUFFER_LIST, count
    )
    return True


def main():
    print("Starting Video Sender...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    except GLib.Error as error:
        print(f"Pipeline creation failed : {error}")
        return 1

    encoder = pipeline.get_by_name("video_encoder")
    vp8_encoder = pipeline.get_by_name("vp8_encoder")
    capsfilter = pipeline.get_by_name("output_caps")
    valve_h264 = pipeline.get_by_name("valve_h264")
    valve_vp8 = pipeline.get_by_name("valve_vp8")

    if None in (encoder, vp8_encoder, capsfilter, valve_h264, valve_vp8):
        print("Failed to find encoders, valves or output caps.")
        pipeline.set_state(Gst.State.NULL)
        return 1

    counter = {"h264": 0, "vp8": 0}
    if not (add_counter(pipeline, "pay_h264", counter, "h264")
            and add_counter(pipeline, "pay_vp8", counter, "vp8")):
        print("Failed to find payloaders.")
        pipeline.set_state(Gst.State.NULL)
        return 1

    loop = GLib.MainLoop()

    state = {
        "pipeline": pipeline,
        "encoder": encoder,
        "vp8_encoder": vp8_encoder,
        "capsfilter": capsfilter,
        "bitrate": VIDEO_BITRATE,
        "valves": {"h264": valve_h264, "vp8": valve_vp8},
        "codec": "h264",
    }

    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message, loop)

    def show_counter():
        print(f"[Sender] payloaded buffers: {counter}")
        return True

    try:
        result = pipeline.set_state(Gst.State.PLAYING)

        if result == Gst.StateChangeReturn.FAILURE:
            print("Failed to start pipeline")
            return 1

        print("Video Sender is running")
        print(f"Device : {VIDEO_DEVICE}")
        print(f"Resolution : {VIDEO_WIDTH}x{VIDEO_HEIGHT}")
        print(f"FPS: {VIDEO_FPS}")
        print(f"Bitrate: {VIDEO_BITRATE} Kbps")
        print("Codec: H264 (type 'vp8' to switch)")
        print(f"Payload Types: H264={H264_PT}, VP8={VP8_PT}")
        print(f"Destination: {DESTINATION_HOST}:{DESTINATION_PORT}")
        print("Press Ctrl+C to stop.")

        # GLib.timeout_add_seconds(2, show_counter)

        threading.Thread(
            target=input_worker,
            args=(state, loop),
            daemon=True
        ).start()

        loop.run()

    except KeyboardInterrupt:
        print("\nStopping Video Sender...")

    finally:
        pipeline.set_state(Gst.State.NULL)
        bus.remove_signal_watch()

    print("Video Sender stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())