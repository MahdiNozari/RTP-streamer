import sys 
import gi

gi.require_version("Gst", "1.0")

from gi.repository import Gst, GLib

LISTEN_ADDRESS = "0.0.0.0"
LISTEN_PORT = "5004"

PAYLOAD_TYPE = 96
CLOCK_RATE = 90000

JITTER_BUFFER_LATENCY = 100


Gst.init(None)

pipeline_description = f"""
    udpsrc
        address={LISTEN_ADDRESS}
        port={LISTEN_PORT}
        caps="application/x-rtp,
            media=(string)video,
            encoding-name=(string)H264,
            payload=(int){PAYLOAD_TYPE},
            clock-rate=(int){CLOCK_RATE}" !
    
    
    rtpjitterbuffer
        name=video_jitter_buffer
        latency={JITTER_BUFFER_LATENCY}
        do-lost=true !
    
    rtph264depay !

    h264parse !

    avdec_h264 !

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
        print("\nEnf of stream")

        loop.quit()

def main():
    print("Starting Video Receiver...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    
    except GLib.Error as error:
        print(f"Pipeline creation failed: {error}")
        return 1
    
    context = {
        "loop" : GLib.MainLoop(),
        "exit_code" : 0,
    }

    loop = context["loop"]

    bus = pipeline.get_bus()

    bus.add_signal_watch()

    bus.connect("message", on_message, context)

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