"""Load the original Piano speaker and microphone tuning into AudioReach."""

from hashlib import sha256
import re
import struct

from .audio_tuning import DAP_OUTPUT_MODE, apply_tuning

RX_SUBGRAPH = 0xb0000002
TX_SUBGRAPH = 0xb00000d5
MIC_SUBGRAPH = 0xb00001bd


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


def _default_params(chunks, subgraph_id, source_instance):
    subgraphs = chunks[b"CSLU"]
    count, = _words(subgraphs, 0, 1)
    offset = 4
    defaults = []
    for _ in range(count):
        subgraph, tables = _words(subgraphs, offset, 2)
        offset += 8
        if subgraph == subgraph_id:
            for index in range(tables):
                keys, table = _words(subgraphs, offset + 8 * index, 2)
                if _words(chunks[b"CAKT"], keys, 1) == (0,):
                    defaults.append(table)
        offset += 8 * tables
    default, = defaults
    keys, variants, definition, lookup = _words(chunks[b"CDLU"], default, 4)
    if keys != 0 or variants != 1:
        raise ValueError("Unexpected default ACDB calibration table")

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
            raise ValueError("Invalid ACDB parameter")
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


def _subgraphs(chunks):
    graphs, pool = chunks[b"GKVL"], chunks[b"POOL"]
    offset = 0
    while offset < len(graphs):
        keys, rows = _words(graphs, offset, 2)
        offset += 8
        for _ in range(rows):
            values = _words(graphs, offset, keys)
            offset += 4 * (keys + 2)
            base, = _words(graphs, offset - 4, 1)
            size, count = _words(pool, base, 2)
            start = base + 8
            for _ in range(count):
                subgraph, length = _words(pool, start, 2)
                end = start + 8 + length
                yield values, subgraph, pool[start + 8:end]
                start = end
            if start != base + 4 + size or start > len(pool):
                raise ValueError("Invalid ACDB graph data")


def _check_control_links(chunks, rx, tx):
    # Each stock graph variant names both control ports and the VI intent.
    # AudioReach opens both subgraphs together and needs this link only once.
    link = struct.pack("<16I", 1, 0x08001061, 52, 1, tx, 0x80000000, rx, 0x80000000,
                       2, 0x08001062, 8, 1, 0x08001231, 0x0800136f, 4, 1)
    seen = set()
    for _, subgraph, data in _subgraphs(chunks):
        if subgraph in (RX_SUBGRAPH, TX_SUBGRAPH):
            if data.count(link) != 1:
                raise ValueError("Invalid FourSemi control link")
            seen.add(subgraph)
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


def _microphone_instances(chunks):
    # Speaker mic, first instance, dual-ADC processing, PCM recording.
    recording = (0xa3000001, 1, 0xad000200, 0xb1000001)
    matches = [data for values, subgraph, data in _subgraphs(chunks)
               if values == recording and subgraph == MIC_SUBGRAPH]
    if len(matches) != 1:
        raise ValueError("Expected one dual-ADC microphone graph")
    graph = matches[0]
    driver_size, = _words(graph, 0, 1)
    size, = _words(graph, 4 + driver_size, 1)
    offset = 8 + driver_size
    if offset + size != len(graph):
        raise ValueError("Invalid microphone graph size")
    params = {}
    while offset < len(graph):
        instance, param, length = _words(graph, offset, 3)
        if instance != 1 or param in params or length % 4 or offset + 12 + length > len(graph):
            raise ValueError("Invalid microphone graph parameter")
        params[param] = _words(graph, offset + 12, length // 4)
        offset += 12 + (length + 7) // 8 * 8
    if offset != len(graph) or not params.get(0x08001002) or not params.get(0x08001004):
        raise ValueError("Missing microphone modules or connections")

    # ACDB groups the modules by container. Connections define signal flow.
    modules = params[0x08001002]
    offset = 1
    instances = {}
    for _ in range(modules[0]):
        subgraph, _, count = modules[offset:offset + 3]
        if subgraph != MIC_SUBGRAPH:
            raise ValueError("Unexpected microphone container")
        offset += 3
        for _ in range(count):
            module, instance = modules[offset:offset + 2]
            if module in instances or instance in instances.values():
                raise ValueError("Duplicate microphone module")
            instances[module] = instance
            offset += 2

    # The stock logger, disabled gain and fan-out to concurrent clients
    # do not alter the samples on the single Linux capture route.
    route = (0x07001015, 0x1000a020, 0x0700101a, 0x07001002,
             0x07001014, 0x07001017, 0x1000a600, 0x07001011)
    if offset != len(modules) or set(instances) != set(route):
        raise ValueError("Unexpected microphone processing modules")
    edges = params[0x08001004]
    expected = {(instances[a], 1, instances[b], 2) for a, b in zip(route, route[1:])}
    if (edges[0] != len(expected) or len(edges) != 1 + 4 * edges[0]
            or {edges[i:i + 4] for i in range(1, len(edges), 4)} != expected):
        raise ValueError("Unexpected microphone signal path")
    if params.get(0x08001061) != (1, instances[0x1000a020], 0x80000001,
                                  instances[0x1000a600], 0x80000000,
                                  2, 0x08001062, 8, 1, 0x1000a04e, 0x0800136f, 4, 1):
        raise ValueError("Invalid ADC switch to recorder NS control link")
    return instances


def _write_microphone(chunks, destination):
    instances = _microphone_instances(chunks)

    def calibration(module):
        return _default_params(chunks, MIC_SUBGRAPH, instances[module])

    # The MFC follows the 48 kHz codec clock and supplies FL/FR at 24 bits.
    if calibration(0x07001015).get(0x08001024) != struct.pack("<I4H", 0xffffffff, 24, 2, 1, 2):
        raise ValueError("Expected 24-bit stereo input to the ADC switch")
    if calibration(0x07001002).get(0x08001026) != bytes(4):
        raise ValueError("Unexpected active microphone gain stage")

    def enabled(module, enable, sizes):
        params = calibration(module)
        if params.pop(enable, None) != struct.pack("<I", 1):
            raise ValueError(f"Disabled microphone module {module:#x}")
        if {key: len(value) for key, value in params.items()} != sizes:
            raise ValueError(f"Invalid microphone calibration for module {module:#x}")
        # Configure coefficients and channel masks before enabling processing.
        params[enable] = struct.pack("<I", 1)
        return params

    adc = enabled(0x1000a020, 0x1000a000, {
        0x1000a001: 12, 0x1000a002: 12, 0x1000a003: 20, 0x1000a004: 2,
        0x1000a005: 2064, 0x1000a006: 4, 0x1000a007: 4, 0x1000a009: 4, 0x1000a00a: 4,
    })
    iir = enabled(0x07001014, 0x08001026, {0x08001020: 16, 0x08001021: 16, 0x08001022: 148})
    drc = enabled(0x07001017, 0x08001026, {0x08001028: 128, 0x08001029: 48})
    ns = enabled(0x1000a600, 0x1000a621, {0x1000a622: 4, 0x1000a623: 4})
    # One channel group covering both PCM channel IDs 1 and 2.
    stereo = struct.pack("<3I", 1, 0x6, 0)
    if (iir[0x08001020] != stereo + struct.pack("<I", 1)
            or not iir[0x08001021].startswith(stereo) or not iir[0x08001022].startswith(stereo)
            or not drc[0x08001029].startswith(stereo)):
        raise ValueError("Expected stereo microphone IIR and compressor calibration")
    if ns[0x1000a622] != bytes(4) or ns[0x1000a623] != struct.pack("<I", 4):
        raise ValueError("Expected recorder noise suppression plan 4")

    _write_config(destination / "mic-adc-config.bin", 0x6061, adc)
    _write_config(destination / "mic-iir-config.bin", 0x6062, iir)
    _write_config(destination / "mic-drc-config.bin", 0x6063, drc)
    _write_config(destination / "mic-ns-config.bin", 0x6064, ns)


def write_calibration(source, destination, policy, speaker_dax):
    data = source.read_bytes()
    if sha256(data).hexdigest() not in policy["acdb_sha256"]:
        raise ValueError("Expected the original Piano Mi_acdb_cal.acdb from a supported HyperOS release")
    xml = speaker_dax.read_bytes()
    if sha256(xml).hexdigest() != policy["dax_sha256"]:
        raise ValueError("Expected the original Piano dax-default.xml from a supported HyperOS release")
    chunks = _chunks(data)
    params = _speaker_params(chunks)
    apply_tuning(params, xml)
    _write_foursemi(chunks, destination.parent)
    _write_microphone(chunks, destination.parent)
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


def stereo_capture(source):
    # The device feeds the DSP at 24 bits. MultiMedia3 provides S16 to applications.
    for endpoint, fmt in ((b"FRONTEND_DAI_MULTIMEDIA3", b"S16_LE"), (b"VA_CODEC_DMA_TX_0", b"S24_LE")):
        old = endpoint + b",\n\t`S16_LE', 48000, 48000, 1, 2,"
        if source.count(old) != 1:
            raise ValueError(f"AudioReach capture endpoint changed: {endpoint.decode()}")
        source = source.replace(old, endpoint + b",\n\t`" + fmt + b"', 48000, 48000, 2, 2,")
    return source


def calibrated_routes(source, include):
    routes = (
        (b"audioreach/subgraph-device-codec-dma-capture.m4", b"piano-capture.m4"),
        (b"VA_CODEC_DMA_TX_0, device110.logger1", b"VA_CODEC_DMA_TX_0, device110.ns"),
        (b"piano/subgraph-device-tdm-playback.m4",
         str(include.with_name("piano-foursemi.m4")).encode()),
        (b"``SECONDARY_TDM_RX_0'', ``MultiMedia1''",
         b"``SECONDARY_TDM_RX_0'', ``MultiMedia1'', ``MultiMedia4''"),
        (b"``MultiMedia1, stream0.logger1''",
         b"``MultiMedia1, stream0.logger1'', ``MultiMedia4, stream3.logger1''"),
    )
    for original, updated in routes:
        if source.count(original) != 1:
            raise ValueError(f"AudioReach board route changed: {original.decode()}")
        source = source.replace(original, updated)
    return b"include(`piano-module.m4')\n" + source + f"\ninclude(`{include}')\n".encode()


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
