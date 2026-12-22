# SPDX-License-Identifier: BSD-3-Clause
include(`audioreach/subgraph.m4') dnl
include(`audioreach/container.m4') dnl
include(`audioreach/module_log.m4') dnl
include(`audioreach/module_mfc.m4') dnl

dnl The two TDM endpoints share the clock, four slots and one-bit sync pulse.
define(`PIANO_TDM_TOKENS', `
                AR_TKN_U32_MODULE_HW_IF_TYPE STR(DEVICE_INTF_TYPE)
                AR_TKN_U32_MODULE_HW_IF_IDX STR(DEVICE_INTF_INDEX)
                AR_TKN_U32_MODULE_FMT_DATA STR(DEVICE_DATA_FORMAT)
                AR_TKN_U16_MODULE_SYNC_SRC STR(TDM_SYNC_SRC)
                AR_TKN_U16_MODULE_CTRL_DATA_OUT_ENABLE STR(TDM_DATA_OUT_ENABLE)
                AR_TKN_U32_MODULE_SLOT_MASK STR(TDM_SLOT_MASK)
                AR_TKN_U16_MODULE_NSLOTS_PER_FRAME STR(TDM_NSLOTS)
                AR_TKN_U16_MODULE_SLOT_WIDTH STR(TDM_SLOT_WIDTH)
                AR_TKN_U16_MODULE_SYNC_MODE "0"
                AR_TKN_U16_MODULE_CTRL_INVERT_SYNC_PULSE STR(TDM_INVERT_SYNC)
                AR_TKN_U16_MODULE_CTRL_SYNC_DATA_DELAY STR(TDM_DATA_DELAY)')

dnl PIANO_MODULE(name, subgraph, container, module, instance, inputs, outputs, destination, type)
define(`PIANO_MODULE', `
SectionVendorTuples."NAME_PREFIX.$1_tuples" {
        tokens "audioreach_tokens"
        tuples."word.u32_data" {
                AR_TKN_U32_MODULE_INSTANCE_ID STR($5)
                AR_TKN_U32_MODULE_ID STR($4)
                AR_TKN_U32_MODULE_MAX_IP_PORTS STR($6)
                AR_TKN_U32_MODULE_MAX_OP_PORTS STR($7)
                AR_TKN_U32_MODULE_SRC_OP_PORT_ID "1"
                AR_TKN_U32_MODULE_DST_IN_PORT_ID STR(ifelse($8, NONE_IID, 0, 2))
                AR_TKN_U32_MODULE_SRC_INSTANCE_ID STR($5)
                AR_TKN_U32_MODULE_DST_INSTANCE_ID STR($8)ifelse($9, src, , `PIANO_TDM_TOKENS')
        }
}

SectionData."NAME_PREFIX.$1_data" {
        tuples "NAME_PREFIX.$1_tuples"
}

SectionData."NAME_PREFIX.$1_config" {
        file "speaker-$1-config.bin"
}

SectionWidget."NAME_PREFIX.$1" {
        index "1"
        type "$9"
        no_pm "true"
        ifelse($9, aif_in, `stream_name "DEVICE_NAME Playback"')
        subseq "10"
        data [
                "NAME_PREFIX.sub_graph$2_data"
                "NAME_PREFIX.container$3_data"
                "NAME_PREFIX.$1_data"
                "NAME_PREFIX.$1_config"
        ]
}')

dnl Both subgraphs belong to the playback DAI. The voltage/current feedback
dnl reaches the protection module over an APM control link, with no capture PCM.
AR_SUBGRAPH(1, DEVICE_DAI_ID, SG_IID_START, APM_SG_PERF_MODE_LOW_LATENCY, APM_SUB_GRAPH_DIRECTION_RX, 0xffffffff)
AR_SUBGRAPH(2, DEVICE_DAI_ID, 0x40d5, APM_SG_PERF_MODE_LOW_LATENCY, APM_SUB_GRAPH_DIRECTION_TX, 0xffffffff)
AR_CONTAINER(1, CONT_IID_START, APM_CONTAINER_TYPE_ID_GC, 8192, APM_CONT_GRAPH_POS_GLOBAL_DEV, APM_PROC_DOMAIN_ID_ADSP)
AR_CONTAINER(2, 0x5250, APM_CONTAINER_TYPE_ID_GC, 4096, APM_CONT_GRAPH_POS_GLOBAL_DEV, APM_PROC_DOMAIN_ID_ADSP)
AR_CONTAINER(3, 0x5256, APM_CONTAINER_TYPE_ID_GC, 4096, APM_CONT_GRAPH_POS_GLOBAL_DEV, APM_PROC_DOMAIN_ID_ADSP)
AR_CONTAINER(4, 0x5122, APM_CONTAINER_TYPE_ID_GC, 4096, APM_CONT_GRAPH_POS_GLOBAL_DEV, APM_PROC_DOMAIN_ID_ADSP)

AR_MODULE_LOG(1, 1, 1, MOD_IID_START, 1, 1, 1, 2, 0x000019ab, 1, 0, eval(MOD_IID_START + 1))
AR_MODULE_MFC(1, 1, 1, eval(MOD_IID_START + 1), 1, 1, 1, 2, 0x6053)
PIANO_MODULE(fsm_rx, 1, 2, 0x10001111, 0x6053, 1, 1, 0x6052, src)
PIANO_MODULE(tdm_rx1, 1, 3, 0x0700100e, 0x6052, 1, 0, NONE_IID, aif_in)
PIANO_MODULE(tdm_tx1, 2, 4, 0x0700100f, 0x6054, 0, 1, 0x6055, buffer)
PIANO_MODULE(fsm_tx, 2, 4, 0x10001110, 0x6055, 1, 1, NONE_IID, src)

SectionGraph."NAME_PREFIX.1 MIXER_PREFIX Graph" {
        index "1"
        lines [
                "NAME_PREFIX.logger1, , MIXER_PREFIX Audio Mixer"
                "NAME_PREFIX.mfc1, , NAME_PREFIX.logger1"
                "NAME_PREFIX.fsm_rx, , NAME_PREFIX.mfc1"
                "NAME_PREFIX.tdm_rx1, , NAME_PREFIX.fsm_rx"
                "DEVICE_NAME Playback, , NAME_PREFIX.tdm_rx1"
                "NAME_PREFIX.fsm_tx, , NAME_PREFIX.tdm_tx1"
        ]
}
