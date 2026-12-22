"""Load the original Piano speaker tuning into the AudioReach topology."""

from hashlib import sha256
import re
import struct


DAP_OUTPUT_MODE = 0x000108de
RX_SUBGRAPH = 0xb0000002
TX_SUBGRAPH = 0xb00000d5


def _words(data, offset, count):
    return struct.unpack_from(f"<{count}I", data, offset)


def _chunks(data):
    result = {}
    offset = 12
    while offset < len(data):
        name, length = struct.unpack_from("<4sI", data, offset)
        offset += 8
        end = offset + length
        if name in result or end > len(data):
            raise ValueError("Invalid ACDB chunk")
        result[name] = data[offset:end]
        offset = end
    return result


def _tag_lookup(tagged, speaker, tag_id):
    count, = _words(tagged, 0, 1)
    definitions = []
    for index in range(count):
        subgraph, tag, definition = _words(tagged, 4 + 12 * index, 3)
        if subgraph == speaker and tag == tag_id:
            definitions.append(definition)
    if len(definitions) != 1:
        raise ValueError(f"Expected one ACDB tag {tag_id:#x} in subgraph {speaker:#x}")
    return definitions[0]


def _tagged_instance(chunks, speaker, tag, module_id):
    definition = _tag_lookup(chunks[b"TMLU"], speaker, tag)
    modules, module, instance = _words(chunks[b"TMDE"], definition, 3)
    if modules != 1 or module != module_id:
        raise ValueError("Unexpected Piano speaker module")
    return instance


def _default_params(chunks, speaker, source_instance):
    subgraphs = chunks[b"CSLU"]
    count, = _words(subgraphs, 0, 1)
    offset = 4
    defaults = []
    for _ in range(count):
        subgraph, tables = _words(subgraphs, offset, 2)
        offset += 8
        if subgraph == speaker:
            for index in range(tables):
                keys, table = _words(subgraphs, offset + 8 * index, 2)
                if _words(chunks[b"CAKT"], keys, 1) == (0,):
                    defaults.append(table)
        offset += 8 * tables
    default, = defaults
    keys, variants, definition, lookup = _words(chunks[b"CDLU"], default, 4)
    if keys != 0 or variants != 1:
        raise ValueError("Unexpected default speaker calibration table")

    pool = chunks[b"POOL"]
    count, = _words(chunks[b"CDDE"], definition, 1)
    if _words(chunks[b"CDDO"], lookup, 1) != (count,):
        raise ValueError("Inconsistent ACDB calibration table")
    params = {}
    for index in range(count):
        instance, param = _words(chunks[b"CDDE"], definition + 4 + 8 * index, 2)
        if instance != source_instance:
            continue
        pointer, = _words(chunks[b"CDDO"], lookup + 4 + 4 * index, 1)
        length, = _words(pool, pointer, 1)
        payload = pool[pointer + 4:pointer + 4 + length]
        if not payload or len(payload) != length or param in params:
            raise ValueError("Invalid speaker parameter")
        params[param] = payload
    return params


def _speaker_params(chunks):
    speaker = 0xb000019f
    instance = _tagged_instance(chunks, speaker, 0x0c000033, 0x100108db)
    params = _default_params(chunks, speaker, instance)
    output_mode = params.get(DAP_OUTPUT_MODE, b"")
    if len(params) != 95 or len(output_mode) != 200 or _words(output_mode, 0, 2) != (1, 4):
        raise ValueError("The speaker DAP calibration must describe four outputs")
    if next(reversed(params)) != 0x08001026 or params[0x08001026] != struct.pack("<I", 1):
        raise ValueError("The speaker DAP must be enabled after calibration")
    return params


def _check_control_links(chunks, rx, tx):
    # Each stock graph variant names both control ports and the VI intent.
    # AudioReach opens both subgraphs together and needs this link only once.
    link = struct.pack("<16I", 1, 0x08001061, 52, 1, tx, 0x80000000, rx, 0x80000000,
                       2, 0x08001062, 8, 1, 0x08001231, 0x0800136f, 4, 1)
    graphs, pool = chunks[b"GKVL"], chunks[b"POOL"]
    seen = set()
    offset = 0
    while offset < len(graphs):
        keys, rows = _words(graphs, offset, 2)
        offset += 8
        for _ in range(rows):
            offset += 4 * (keys + 2)
            base, = _words(graphs, offset - 4, 1)
            size, count = _words(pool, base, 2)
            start = base + 8
            for _ in range(count):
                subgraph, length = _words(pool, start, 2)
                end = start + 8 + length
                if subgraph in (RX_SUBGRAPH, TX_SUBGRAPH):
                    if pool[start + 8:end].count(link) != 1:
                        raise ValueError("Invalid FourSemi control link")
                    seen.add(subgraph)
                start = end
            if start != base + 4 + size or start > len(pool):
                raise ValueError("Invalid ACDB graph data")
    if seen != {RX_SUBGRAPH, TX_SUBGRAPH}:
        raise ValueError("Missing FourSemi subgraph")


def _tdm_params(chunks, subgraph, tag, module):
    instance = _tagged_instance(chunks, subgraph, tag, module)
    table = _tag_lookup(chunks[b"MTKT"], subgraph, tag)
    keys, rows = _words(chunks[b"MTLU"], table, 2)
    if (keys, rows) != (1, 4):
        raise ValueError("Unexpected TDM channel count table")
    for channels in range(1, 5):
        key, definition, lookup = _words(chunks[b"MTLU"], table + 8 + 12 * (channels - 1), 3)
        if key != channels or _words(chunks[b"MTDE"], definition, 3) != (1, instance, 0x0800101b):
            raise ValueError("Unexpected TDM interface parameter")
        count, pointer = _words(chunks[b"MTDO"], lookup, 2)
        # Secondary LPAIF, internal sync, four 32-bit slots, short sync,
        # normal polarity, data delayed one bit clock.
        frame = struct.pack("<IIIHHI6H", 28, 0, 1, 1, 1, (1 << channels) - 1, 4, 32, 0, 0, 1, 0)
        if count != 1 or chunks[b"POOL"][pointer:pointer + len(frame)] != frame:
            raise ValueError("Unexpected Piano TDM frame")

    # The driver programs the media format and frame size factor. The machine
    # driver owns the shared clock, so don't request it again from both ports.
    params = _default_params(chunks, subgraph, instance)
    if (params.pop(0x08001017, None) != struct.pack("<IHHI", 48000, 32, 4, 1)
            or params.pop(0x08001018, None) != struct.pack("<I", 1)):
        raise ValueError("Expected four 32-bit TDM channels at 48 kHz")
    if params.pop(0x0800113c, None) != struct.pack("<4I", 0, 0, 4, 0):
        raise ValueError("Unexpected TDM clock configuration")
    expected = {0x0800106a: struct.pack("<I", 2 if subgraph == RX_SUBGRAPH else 1)}
    if subgraph == TX_SUBGRAPH:
        expected[0x0800108a] = struct.pack("<5H", 4, 48, 49, 50, 51)
    if params != expected:
        raise ValueError("Unexpected TDM lanes or feedback channel map")
    return params


def _write_foursemi(chunks, destination):
    rx = _tagged_instance(chunks, RX_SUBGRAPH, 0xc0000029, 0x10001111)
    tx = _tagged_instance(chunks, TX_SUBGRAPH, 0xc0000028, 0x10001110)
    _check_control_links(chunks, rx, tx)
    playback = _default_params(chunks, RX_SUBGRAPH, rx)
    feedback = _default_params(chunks, TX_SUBGRAPH, tx)
    if (list(playback) != [0x10001fb0, 0x10001fc2, 0x11111611]
            or len(playback[0x10001fb0]) != 6180
            or playback[0x10001fb0][4:8] != b"DBCA"
            or len(playback[0x10001fc2]) != 8
            or playback[0x11111611] != struct.pack("<I", 1)
            or list(feedback) != [0x10001fc2, 0x11111601]
            or len(feedback[0x10001fc2]) != 8
            or feedback[0x11111601] != struct.pack("<I", 1)):
        raise ValueError("Invalid FourSemi speaker calibration")
    mfc = _default_params(chunks, RX_SUBGRAPH, 0x4032)
    if mfc.get(0x08001024) != struct.pack("<I6H", 48000, 32, 4, 1, 2, 4, 5):
        raise ValueError("Unexpected Piano speaker channel map")
    sink = _tdm_params(chunks, RX_SUBGRAPH, 0xc0000004, 0x0700100e)
    source = _tdm_params(chunks, TX_SUBGRAPH, 0xc0000005, 0x0700100f)
    _write_config(destination / "speaker-tdm_rx1-config.bin", 0x6052, sink)
    _write_config(destination / "speaker-fsm_rx-config.bin", 0x6053, playback)
    _write_config(destination / "speaker-tdm_tx1-config.bin", 0x6054, source)
    _write_config(destination / "speaker-fsm_tx-config.bin", 0x6055, feedback)


def write_calibration(source, destination, policy):
    data = source.read_bytes()
    if sha256(data).hexdigest() not in policy["acdb_sha256"]:
        raise ValueError("Expected the original Piano Mi_acdb_cal.acdb from a supported HyperOS release")
    chunks = _chunks(data)
    params = _speaker_params(chunks)
    _write_foursemi(chunks, destination.parent)
    # Android applies the speaker profile after loading ACDB. The mode 1
    # payload carries two input rows; the remaining coefficient slots are zero.
    stereo = struct.pack("<2I8i", 1, 4, *policy["stereo_matrix"])
    params[DAP_OUTPUT_MODE] = stereo.ljust(len(params[DAP_OUTPUT_MODE]), b"\0")
    _write_config(destination, policy["instance"], params)


def _write_config(destination, instance, params):
    result = bytearray()
    for param, payload in params.items():
        result.extend(struct.pack("<4I", instance, param, len(payload), 0))
        result.extend(payload)
        result.extend(bytes(-len(payload) % 8))
    # The ALSA AudioReach driver expects the payload byte count, followed by
    # the static-configuration type and two reserved words.
    destination.write_bytes(struct.pack("<4I", len(result), 0x01001006, 0, 0) + result)


def add_speaker_route(source, include):
    routes = (
        (b"piano/subgraph-device-tdm-playback.m4",
         str(include.with_name("piano-foursemi.m4")).encode()),
        (b"``SECONDARY_TDM_RX_0'', ``MultiMedia1''",
         b"``SECONDARY_TDM_RX_0'', ``MultiMedia1'', ``MultiMedia4''"),
        (b"``MultiMedia1, stream0.logger1''",
         b"``MultiMedia1, stream0.logger1'', ``MultiMedia4, stream3.logger1''"),
    )
    for original, updated in routes:
        if source.count(original) != 1:
            raise ValueError(f"AudioReach speaker mixer changed: {original.decode()}")
        source = source.replace(original, updated)
    return source + f"\ninclude(`{include}')\n".encode()


def route_speaker(topology, instance):
    dap = topology.index(b'SectionVendorTuples."stream3.dap1_tuples"')
    widget = topology.index(b'SectionWidget."stream3.dap1"')
    end = topology.index(b'\n}\n', widget) + 3
    logger = topology.index(b'SectionVendorTuples."stream3.logger1_tuples"')
    topology = topology[:logger] + topology[dap:end] + b'\n' + topology[logger:dap] + topology[end:]
    mfc = re.compile(rb'(SectionVendorTuples\."stream3\.mfc1_tuples" \{.*?)'
                     rb'(AR_TKN_U32_MODULE_DST_INSTANCE_ID )"24837"', re.S)
    topology, matches = mfc.subn(lambda match: match[1] + match[2] + f'"{instance}"'.encode(), topology)
    if matches != 1:
        raise ValueError("AudioReach speaker MFC destination changed")

    original = b'"stream3.logger1, , stream3.mfc1"'
    if topology.count(original) != 1:
        raise ValueError("AudioReach speaker PCM route changed")
    topology = topology.replace(original, b'"stream3.dap1, , stream3.mfc1"\n'
                                b'                "stream3.logger1, , stream3.dap1"')
    return topology.replace(b'stream3.vol_ctrl3', b'stream3.vol3')
