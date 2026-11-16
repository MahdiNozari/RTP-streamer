import sys
import gi

gi.require_version("Gst", "1.0")

from gi.repository import Gst, GLib

AUDIO_BITRATE = 64000

AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2

AUDIO_FRAME_SIZE = 20

DESTINATION_HOST = "127.0.0.1"
DESTINATION_PORT = 5006

PAYLOAD_TYPE = 97


Gst.init(None)

pipeline_description = f"""
    pulsesrc !

    audio/x-raw,
        rate={AUDIO_SAMPLE_RATE},
        channels={AUDIO_CHANNELS} !

    audioconvert !

    audioresample !

    audio/x-raw,
        format=S16LE,
        channels={AUDIO_CHANNELS} !
    
    opusenc
        bitrate={AUDIO_BITRATE}
        frame-size={AUDIO_FRAME_SIZE} !
    
    rtpopuspay
        pt={PAYLOAD_TYPE} !
    
    udpsink
        host={DESTINATION_HOST}
        port={DESTINATION_PORT}
        sync=false
        async=false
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

def main():
    print("Starting Audio Sender...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    
    except GLib.Error as error:
        print(f"Pipeline creation failed : {error}")
        return 1
    
    context = {
        "loop" : GLib.MainLoop(),
        "exit_code" : 0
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
        

        print("Audio Sender is running")

        print(f"Sample Rate: {AUDIO_SAMPLE_RATE} Hz")
        print(f"Channels: {AUDIO_CHANNELS}")
        print(f"Bitrate: {AUDIO_BITRATE // 1000} Kbps")
        print(f"Codec: Opus")
        print(f"Frame Size: {AUDIO_FRAME_SIZE} ms")

        print(f"Destination: {DESTINATION_HOST}:{DESTINATION_PORT}")

        print(f"Payload Type: {PAYLOAD_TYPE}")

        print("Press Ctrl+C to stop.")

        loop.run()

    except KeyboardInterrupt:
        print("\nStopping Audio Sender...")
    
    finally:
        pipeline.set_state(Gst.State.NULL)
        bus.remove_signal_watch()
    
    print("Audio Sender stopped")

    return context["exit_code"]

if __name__ == "__main__":
    sys.exit(main())