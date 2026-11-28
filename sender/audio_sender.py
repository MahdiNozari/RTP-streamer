import sys
import gi
import threading


gi.require_version("Gst", "1.0")

from gi.repository import Gst, GLib

AUDIO_BITRATE = 64000
SUPPORTED_AUDIO_BITRATES = (32000,64000,128000)

AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2

AUDIO_FRAME_SIZE = 20

DESTINATION_HOST = "127.0.0.1"
DESTINATION_PORT = 5006

PAYLOAD_TYPE = 97


Gst.init(None)

pipeline_description = f"""
    rtpbin
        name=rtpbin
    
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
        name=audio_encoder
        bitrate={AUDIO_BITRATE}
        frame-size={AUDIO_FRAME_SIZE} !
    
    rtpopuspay
        pt={PAYLOAD_TYPE} !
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
        port=5009
        sync=false
        async=false
    
    udpsrc
        port=5011 !
    rtpbin.recv_rtcp_sink_0

"""

def change_audio_bitrate(encoder, bitrate):
    encoder.set_property("bitrate", bitrate)
    current_bitrate = encoder.get_property("bitrate")
    print(
        f"\nAudio Bitrate changed to "
        f"{current_bitrate // 1000} Kbps"
    )
    
    return GLib.SOURCE_REMOVE


def bitrate_input_worker(encoder, loop):
    while True:
        
        try:
            command = input(
                "\nEnter new Bitrate (32/64/128 Kbps) "
                "or 'q' to quit: "
            ).strip().lower()
        except EOFError:
            GLib.idle_add(loop.quit)
            break

        if command == "q":
            print("\nStopping Audio Sender...")
            GLib.idle_add(loop.quit)
            break

        try:
            bitrate_kbps = int(command)
        
        except ValueError:
            print("Invalid input.Enter 32, 64 or 128")
            continue

        bitrate = bitrate_kbps * 1000

        if bitrate not in SUPPORTED_AUDIO_BITRATES:
            print("Supported Bitrates: 32, 64, 128 Kbps")
            continue

        GLib.idle_add(
            change_audio_bitrate,
            encoder,
            bitrate
        )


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
    
    encoder = pipeline.get_by_name("audio_encoder")

    if encoder is None:
        print("Failed to find Opus Encoder.")
        pipeline.set_state(Gst.State.NULL)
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



        input_thread = threading.Thread(
            target=bitrate_input_worker,
            args=(encoder, loop),
            daemon=True
        )

        input_thread.start()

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