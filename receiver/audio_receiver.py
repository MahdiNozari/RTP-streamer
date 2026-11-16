import sys
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

LISTEN_ADDRESS = "0.0.0.0"
LISTEN_PORT = 5006

PAYLOAD_TYPE = 97
CLOCK_RATE = 48000

AUDIO_CHANNELS = 2

JITTER_BUFFER_LATENCY = 200

Gst.init(None)

pipeline_description = f"""
    udpsrc
        address={LISTEN_ADDRESS}
        port={LISTEN_PORT}
        caps="application/x-rtp,
            media=(string)audio,
            encoding-name=(string)OPUS,
            payload=(int){PAYLOAD_TYPE},
            clock-rate=(int){CLOCK_RATE},
            encoding-params=(string){AUDIO_CHANNELS}" !
    
    rtpjitterbuffer
        name=audio_jitter_buffer
        latency={JITTER_BUFFER_LATENCY}
        do-lost=true !
    
    rtpopusdepay !
    opusdec !
    audioconvert !
    audioresample !
    autoaudiosink sync=true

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
    print("Starting Audio Receiver...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    
    except GLib.Error as error:
        print(f"Pipeline creation failed : {error}")
        return 1
    
    context = {
        "loop": GLib.MainLoop(),
        "exit_code": 0,
    }

    loop = context["loop"]

    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message, context)


    try : 
        result = pipeline.set_state(Gst.State.PLAYING)
        
        if result == Gst.StateChangeReturn.FAILURE:
            print("Failed to start pipeline")
            context["exit_code"] = 1
            return context["exit_code"]

        print("Audio Receiver is running")

        print(f"Listening Address: {LISTEN_ADDRESS}")
        print(f"Listening Port: {LISTEN_PORT}")

        print(f"Codec: Opus")
        print(f"Sample Rate: {CLOCK_RATE} Hz")
        print(f"Channels: {AUDIO_CHANNELS}")

        print(f"Payload Type: {PAYLOAD_TYPE}")

        print(
            f"Jitter Buffer Latency: "
            f"{JITTER_BUFFER_LATENCY} ms"
        )

        print("Waiting for RTP audio packets...")
        print("Press Ctrl+C to stop.")

        loop.run()

    except KeyboardInterrupt:
        print("\nStopping Audio Receiver...")
    
    finally:
        pipeline.set_state(Gst.State.NULL)
        bus.remove_signal_watch()
    
    print("Audio Receiver stopped")

    return context["exit_code"]

if __name__ == "__main__":
    sys.exit(main())