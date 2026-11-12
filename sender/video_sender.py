import sys
import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib


VIDEO_DEVICE = "/dev/video0"

VIDEO_WIDTH = 640
VIDEO_HEIGHT = 480
VIDEO_FPS = 30

VIDEO_BITRATE = 1000

DESTINATION_HOST = "127.0.0.1"
DESTINATION_PORT = 5004

PAYLOAD_TYPE = 96


Gst.init(None)

pipeline_description = f"""
    v4l2src device={VIDEO_DEVICE} !
    video/x-raw,format=YUY2,
        width={VIDEO_WIDTH},
        height={VIDEO_HEIGHT},
        framerate={VIDEO_FPS}/1 !
    videoconvert !
    x264enc
        tune=zerolatency
        bitrate={VIDEO_BITRATE}
        speed-preset=ultrafast
        key-int-max=30 !
    h264parse !
    rtph264pay
        pt={PAYLOAD_TYPE}
        config-interval=1 !
    udpsink
        host={DESTINATION_HOST}
        port={DESTINATION_PORT}
        sync=false
        async=false

"""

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
    
    except GLib.Error as error:
        print(f"Pipeline creation failed : {error}")
        return 1
    
    loop = GLib.MainLoop()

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