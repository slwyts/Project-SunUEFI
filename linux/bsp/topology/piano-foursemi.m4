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
PIANO_MODULE(fsm_rx, 1, 2, 0x10001111, 0x6053, 1, 1, 0x6052, src, speaker)
PIANO_MODULE(tdm_rx1, 1, 3, 0x0700100e, 0x6052, 1, 0, NONE_IID, aif_in, speaker)
PIANO_MODULE(tdm_tx1, 2, 4, 0x0700100f, 0x6054, 0, 1, 0x6055, buffer, speaker)
PIANO_MODULE(fsm_tx, 2, 4, 0x10001110, 0x6055, 1, 1, NONE_IID, src, speaker)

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
