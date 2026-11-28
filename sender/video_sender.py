import sys
import gi
import threading


gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib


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
SUPPORTED_VIDEO_BITRATES = (500,1000,2000,4000)

DESTINATION_HOST = "127.0.0.1"
DESTINATION_PORT = 5004

PAYLOAD_TYPE = 96


Gst.init(None)

pipeline_description = f"""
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



    x264enc
        name=video_encoder
        tune=zerolatency
        bitrate={VIDEO_BITRATE}
        speed-preset=ultrafast
        key-int-max=30 !
    h264parse name=video_parser !
    rtph264pay
        pt={PAYLOAD_TYPE}
        config-interval=1 !
    rtpbin.send_rtp_sink_0
    
    rtpbin
        name=rtpbin
    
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


def change_video_bitrate(state, bitrate):
    state["bitrate"] = bitrate
    encoder = state["encoder"]
    encoder.set_property("bitrate",bitrate)

    print(f"\nVideo bitrate changed to {encoder.get_property('bitrate')} Kbps")
    return GLib.SOURCE_REMOVE



def print_encoder_caps(state):
    pad = state["encoder"].get_static_pad("sink")
    caps = pad.get_current_caps()

    if caps is None:
        print("\nEncoder caps: None")
    else:
        print(f"\nEncoder caps: {caps.to_string()}")

    return GLib.SOURCE_REMOVE


def change_video_mode(state, capsfilter, width, height, fps):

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

    capsfilter.set_property("caps", caps)
    GLib.timeout_add(500, print_encoder_caps, state)

    print(
        f"\nRequested Video Mode: "
        f"{width}x{height} @ {fps} FPS"
    )

    return GLib.SOURCE_REMOVE



def bitrate_input_worker(state, capsfilter, loop):

    while True:

        try:
            command = input(
                "\nEnter Bitrate (500/1000/2000/4000 Kbps)"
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



        if command in SUPPORTED_VIDEO_MODES:

            width, height, fps = SUPPORTED_VIDEO_MODES[command]

            GLib.idle_add(
                change_video_mode,
                state,
                capsfilter,
                width,
                height,
                fps
            )

            continue



        try:
            bitrate = int(command)

        except ValueError:
            print("Invalid input.")
            continue

        if bitrate not in SUPPORTED_VIDEO_BITRATES:
            print(
                "Supported Bitrates: "
                "500, 1000, 2000, 4000 Kbps"
            )
            continue

        GLib.idle_add(
            change_video_bitrate,
            state,
            bitrate
        )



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



def main():
    print("Starting Video Sender...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)

        encoder = pipeline.get_by_name("video_encoder")
        capsfilter = pipeline.get_by_name("output_caps")

        if encoder is None or capsfilter is None:
            print("Failed to find Video Encoder or Output Caps.")
            pipeline.set_state(Gst.State.NULL)
            return 1

    
    except GLib.Error as error:
        print(f"Pipeline creation failed : {error}")
        return 1
    
    loop = GLib.MainLoop()

    state = {
        "pipeline": pipeline,
        "encoder": encoder,
        "bitrate": VIDEO_BITRATE
    }

    bus = pipeline.get_bus()
    bus.add_signal_watch()

    bus.connect("message", on_message, loop)

    try:
        result = pipeline.set_state(Gst.State.PLAYING)

        if result == Gst.StateChangeReturn.FAILURE:
            print("Failed to start pipeline")
            pipeline.set_state(Gst.State.NULL)
            return 1
        
        print("Video Sender is running")
        print(f"Device : {VIDEO_DEVICE}")
        print(f"Resolution : {VIDEO_WIDTH}x{VIDEO_HEIGHT}")
        print(f"FPS: {VIDEO_FPS}")
        print(f"Bitrate: {VIDEO_BITRATE} Kbps")
        print(f"Destination: {DESTINATION_HOST}:{DESTINATION_PORT}")
        print("Press Ctrl+C to stop.")

        print(
            "Supported Video Bitrates: "
            "500, 1000, 2000, 4000 Kbps"
        )

        print("Enter a new Bitrate while Streaming is running.")
        
        
        input_thread = threading.Thread(
            target=bitrate_input_worker,
            args=(state, capsfilter, loop),
            daemon=True
        )

        input_thread.start()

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