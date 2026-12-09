# RTP Audio & Video Streaming System

A real-time audio and video streaming application developed using **Python, GStreamer, and RTP/RTCP protocols**.

The project enables real-time transmission of audio and video streams over UDP, with configurable encoding parameters and receiver-side processing.

## Overview

This application implements a real-time multimedia streaming system based on the RTP (Real-time Transport Protocol).

It consists of two main components:

- **Sender:** Captures, encodes, packetizes, and transmits audio and video streams over UDP.
- **Receiver:** Receives RTP packets, handles buffering, decodes the incoming streams, and renders audio and video.

The system uses RTCP (RTP Control Protocol) to support streaming feedback and monitoring.

## Features

- Real-time audio and video streaming.
- RTP-based media transport over UDP.
- RTCP support for streaming feedback and monitoring.
- Multiple audio and video codec configurations.
- Dynamic video bitrate adjustment.
- Configurable video resolution and frame rate.
- Configurable audio bitrate.
- Adjustable receiver-side jitter buffer.
- Real-time streaming statistics.
- Network condition emulation support.

## Supported Codecs

| Media Type | Codecs |
|---|---|
| Video | H.264, VP8 |
| Audio | Opus, PCMU |

## System Components

### Sender

The Sender is responsible for preparing and transmitting multimedia streams.

Its main responsibilities include:

- Audio and video capture.
- Media encoding.
- RTP packetization.
- UDP transmission.
- Configurable encoding parameters.

### Receiver

The Receiver processes incoming multimedia streams.

Its main responsibilities include:

- RTP packet reception.
- Jitter buffer management.
- RTP depayloading.
- Audio and video decoding.
- Media playback.
- Streaming statistics and monitoring.

### Network Communication

The application uses RTP over UDP for media transmission and RTCP for control and feedback information.

| Stream | UDP Port |
|---|---:|
| Video RTP | 5004 |
| Video RTCP | 5005 |
| Video RTCP Feedback | 5007 |
| Audio RTP | 5006 |
| Audio RTCP | 5009 |
| Audio RTCP Feedback | 5011 |

## Technologies

- **Python** – Application logic and stream management.
- **GStreamer** – Multimedia processing and pipeline management.
- **RTP** – Real-time audio and video transport.
- **RTCP** – Streaming control and feedback.
- **UDP** – Network transport.
- **Linux** – Development and execution environment.

## Requirements

- Linux
- Python 3
- GStreamer
- Required GStreamer plugins for H.264, VP8, Opus, and PCMU
- Python dependencies used by the application

## Project Structure

```text
RTPstreamer/
├── sender/
├── receiver/
└── README.md
```

## Getting Started

Clone the repository:

```bash
git clone <repository-url>
cd RTPstreamer
```

Install the required system packages and Python dependencies.

Start the Receiver and then launch the Sender to establish the audio and video streams.

Refer to the application scripts and configuration files for execution details.

## Purpose

The purpose of this project is to implement and explore real-time multimedia communication using RTP/RTCP, including media encoding, packet transmission, jitter buffer management, and receiver-side stream processing.
