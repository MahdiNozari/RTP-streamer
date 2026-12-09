import sys
import gi
import threading

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

AUDIO_BITRATE = 64000
SUPPORTED_AUDIO_BITRATES = (32000, 64000, 128000)

AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_FRAME_SIZE = 20

DESTINATION_HOST = "127.0.0.1"
DESTINATION_PORT = 5006

OPUS_PT = 97
PCMU_PT = 0

CODECS = ("opus", "pcmu")

Gst.init(None)

pipeline_description = f"""
    rtpbin
        name=rtpbin

    pulsesrc !
    audioconvert !
    audioresample !
    audio/x-raw,rate={AUDIO_SAMPLE_RATE},channels={AUDIO_CHANNELS} !
    output-selector
        name=osel

    osel. !
    queue
        name=q_opus !
    audioconvert !
    audioresample !
    opusenc
        name=audio_encoder
        bitrate={AUDIO_BITRATE}
        frame-size={AUDIO_FRAME_SIZE} !
    rtpopuspay
        name=pay_opus
        pt={OPUS_PT} !
    isel.

    osel. !
    queue
        name=q_pcmu !
    audioconvert !
    audioresample !
    audio/x-raw,rate=8000,channels=1 !
    mulawenc !
    rtppcmupay
        name=pay_pcmu
        pt={PCMU_PT} !
    isel.

    input-selector
        name=isel !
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
    print(f"\nAudio Bitrate changed to {current_bitrate // 1000} Kbps")
    return GLib.SOURCE_REMOVE


def change_codec(context, codec):
    if codec == context["codec"]:
        print(f"\nAlready using {codec}.")
        return GLib.SOURCE_REMOVE

    out_pad, in_pad = context["switch_pads"][codec]

    context["osel"].set_property("active-pad", out_pad)
    context["isel"].set_property("active-pad", in_pad)
    context["codec"] = codec

    print(f"\nCodec switched to {codec.upper()}")
    return GLib.SOURCE_REMOVE


def input_worker(context, loop):
    while True:
        try:
            command = input(
                "\nEnter Bitrate (32/64/128), 'opus', 'pcmu' or 'q': "
            ).strip().lower()
        except EOFError:
            GLib.idle_add(loop.quit)
            break

        if command == "q":
            print("\nStopping Audio Sender...")
            GLib.idle_add(loop.quit)
            break

        if command in CODECS:
            GLib.idle_add(change_codec, context, command)
            continue

        try:
            bitrate_kbps = int(command)
        except ValueError:
            print("Invalid input. Enter 32, 64, 128, opus, pcmu or q")
            continue

        bitrate = bitrate_kbps * 1000

        if bitrate not in SUPPORTED_AUDIO_BITRATES:
            print("Supported Bitrates: 32, 64, 128 Kbps")
            continue

        if context["codec"] != "opus":
            print("Bitrate applies only to Opus (it will be used when you switch back).")

        GLib.idle_add(change_audio_bitrate, context["encoder"], bitrate)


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


def find_switch_pads(pipeline, queue_name, payloader_name):
    queue = pipeline.get_by_name(queue_name)
    payloader = pipeline.get_by_name(payloader_name)

    if queue is None or payloader is None:
        return None

    out_pad = queue.get_static_pad("sink").get_peer()
    in_pad = payloader.get_static_pad("src").get_peer()

    if out_pad is None or in_pad is None:
        return None

    return out_pad, in_pad


def main():
    print("Starting Audio Sender...")

    try:
        pipeline = Gst.parse_launch(pipeline_description)
    except GLib.Error as error:
        print(f"Pipeline creation failed : {error}")
        return 1

    osel = pipeline.get_by_name("osel")
    isel = pipeline.get_by_name("isel")
    encoder = pipeline.get_by_name("audio_encoder")

    if osel is None or isel is None or encoder is None:
        print("Failed to find selectors or encoder.")
        return 1

    opus_pads = find_switch_pads(pipeline, "q_opus", "pay_opus")
    pcmu_pads = find_switch_pads(pipeline, "q_pcmu", "pay_pcmu")

    if opus_pads is None or pcmu_pads is None:
        print("Failed to find selector pads.")
        return 1

    context = {
        "loop": GLib.MainLoop(),
        "exit_code": 0,
        "osel": osel,
        "isel": isel,
        "encoder": encoder,
        "switch_pads": {"opus": opus_pads, "pcmu": pcmu_pads},
        "codec": "opus",
    }

    loop = context["loop"]

    osel.set_property("active-pad", opus_pads[0])
    isel.set_property("active-pad", opus_pads[1])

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
        print("Codec: Opus (type 'pcmu' to switch)")
        print(f"Frame Size: {AUDIO_FRAME_SIZE} ms")
        print(f"Destination: {DESTINATION_HOST}:{DESTINATION_PORT}")
        print(f"Payload Types: Opus={OPUS_PT}, PCMU={PCMU_PT}")

        threading.Thread(
            target=input_worker,
            args=(context, loop),
            daemon=True
        ).start()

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