"""Apply the original landscape speaker tuning to Piano's DAP calibration."""

import struct
import xml.etree.ElementTree as ET


DAP_OUTPUT_MODE = 0x000108de

# libdlbdsservice maps XML fields to DAP commands. libhwdapaidl maps those
# commands to the AudioReach IDs below. Leave unrelated ACDB settings intact.
_TUNING = {
    0x10730: "virtual-bass-rolloff-gain",
    0x10731: "virtual-bass-harmgains",
    0x10732: "virtual-bass-blend-linear-gain",
    0x10733: "virtual-bass-hybgains",
    0x10734: "virtual-bass-mix-frequency",
    0x10735: "virtual-bass-compressor-tuning",
    0x10747: "speaker-virtualizer-mode",
    0x10749: "advanced-speaker-virtualizer-rendering-config",
    0x1074a: "advanced-speaker-virtualizer-start-bin",
    0x1074e: "regulator-sibilance-suppress-enable",
    0x10759: "audio-optimizer-enable",
    0x1075a: "bass-mbdrc-enable",
    0x1075b: "bass-mbdrc-tuning",
    0x1075f: "virtual-bass-blend-linear-gain-separated",
    0x10760: "high-pass-filter-enable",
    0x10761: "high-pass-filter-cutoff-frequency-index",
    0x10763: "regulator-distortion-slope",
    0x10764: "regulator-overdrive",
    0x10765: "regulator-timbre-preservation",
    0x10767: "dynamic-speaker-optimization-amount",
    0x108df: "complex-equalizer-enable",
    0x108e1: "virtualizer-front-speaker-angle",
    0x108ed: "height-filter-mode",
    0x108ef: "bass-enhancer-boost",
    0x108f0: "bass-enhancer-cutoff-frequency",
    0x108f4: "regulator-enable",
    0x108f7: "regulator-speaker-dist-enable",
}

_PROFILE = {
    0x10742: "advanced-headphone-virtualizer-rendering-config",
    0x10746: "reverb-suppression-amount",
    0x108e5: "mi-ieq-steering-enable",
    0x108e6: "mi-dv-leveler-steering-enable",
    0x108e8: "mi-surround-compressor-steering-enable",
    0x108e9: "mi-adaptive-virtualizer-steering-enable",
}

_SPEAKER = {
    0x10739: "dialog-enhancer-amount",
    0x10757: "volmax-boost",
    0x1075c: "virtualizer-start-band",
}

_CHANNELS = ("left", "right", "left-surround", "right-surround")


def _one(node, path):
    matches = node.findall(path)
    if len(matches) != 1:
        raise ValueError(f"Expected one Dolby {path} in {node.tag}")
    return matches[0]


def _integer(value):
    if value in ("true", "false"):
        return int(value == "true")
    return int(value)


def _values(node, name):
    return [_integer(x) for x in _one(node, name).get("value", "").split(",")]


def _channel_rows(data, name, width):
    result = [len(_CHANNELS), width]
    for channel in _CHANNELS:
        row = _values(data, f"{name}-{channel}")
        if len(row) != width:
            raise ValueError(f"Expected {width} values for {name}-{channel}")
        result.extend(row)
    return result


def _bands(data, path, columns):
    bands = data.findall(path)
    if len(bands) != 20:
        raise ValueError(f"Expected 20 Dolby bands in {path}")
    return [_integer(band.get(key, "")) for key in columns for band in bands]


def _speaker_matrix(data):
    # Mode 15 mixes twelve virtual channels into four physical outputs,
    # including when the stream feeding DAP is stereo.
    rows = _one(data, "output-mode/mix_matrix").findall("element")
    matrices = [row.get("value") for row in rows if row.get("value", "").startswith("15,")]
    if len(matrices) != 1:
        raise ValueError("Expected one Dolby mode 15 speaker matrix")
    matrix = list(map(int, matrices[0].split(",")))
    if len(matrix) != 50 or matrix[1] != 48:
        raise ValueError("Expected 48 Dolby mode 15 coefficients")
    # The XML counts coefficients. DAP counts output channels.
    return [15, len(_CHANNELS), *matrix[2:]]


def apply_tuning(params, xml_bytes):
    """Apply the XML speaker profile in place, preserving ACDB enable order."""
    root = ET.fromstring(xml_bytes)
    tuning = _one(root, "tuning[@name='speaker_spatializer_90']")
    if (tuning.get("endpoint_type"), tuning.get("tuned_rate"),
            tuning.get("output_channels"), tuning.get("orientation")) != ("speaker", "48000", "4", "1"):
        raise ValueError("Expected four 48 kHz landscape speakers")
    data = _one(tuning, "data")
    profile = _one(root, "profile[@id='4']/data")
    speaker = _one(profile, "endpoint_type[@id='speaker']")

    # The XML already uses DAP fixed-point units. Each value occupies a
    # signed 32-bit word, including the complex filter's 16-bit coefficients.
    words = {pid: _values(data, name) for pid, name in _TUNING.items()}
    words.update({pid: _values(profile, name) for pid, name in _PROFILE.items()})
    words.update({pid: _values(speaker, name) for pid, name in _SPEAKER.items()})
    if (tuning.get("mono_device") != "false" or _values(speaker, "virtualizer-enable") != [1]
            or words[0x10747] != [3]):
        raise ValueError("Dolby mode 15 requires speaker virtualization in mode 3")
    words[DAP_OUTPUT_MODE] = _speaker_matrix(data)

    # VirtualBassEnableTranslator clears the mode when this profile disables
    # virtual bass. The global virtual bass type (VBON) stays at its ACDB value.
    enabled, = _values(speaker, "virtual-bass-process-enable")
    words[0x108f8] = _values(data, "virtual-bass-mode") if enabled else [0]

    gains = ["gain_" + name.replace("-", "_") for name in _CHANNELS]
    optimizer = _bands(data, "audio-optimizer-bands/band_optimizer", ["frequency", *gains])
    regulator = _bands(data, "regulator-tuning/band_regulator",
                       ["frequency", "threshold_low", "threshold_high", "isolated_band"])
    if optimizer[:20] != regulator[:20] or optimizer[:20] != sorted(set(optimizer[:20])):
        raise ValueError("Inconsistent Dolby speaker band frequencies")
    words[0x108ec] = [20, 4, *optimizer]
    words[0x108f5] = [20, *regulator]
    words[0x108f6] = [4, *_values(data, "regulator-stress-amount")]
    words[0x1074f] = _channel_rows(data, "regulator-sibilance-suppress-amounts", 6)
    # Each CEQT channel starts with one headroom word followed by 77
    # real/imaginary pairs. DSOI counts speaker pairs.
    words[0x108e0] = _channel_rows(data, "complex-equalizer-tuning", 155)
    words[0x10769] = [2, *_values(data, "dynamic-speaker-optimization-speaker-interval")]

    updates = {}
    for pid, values in words.items():
        if len(params.get(pid, b"")) != 4 * len(values):
            raise ValueError(f"Unexpected speaker DAP parameter size for {pid:#x}")
        updates[pid] = struct.pack(f"<{len(values)}i", *values)
    params.update(updates)
