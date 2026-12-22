# SPDX-License-Identifier: BSD-3-Clause
include(`audioreach/subgraph.m4') dnl
include(`audioreach/container.m4') dnl
include(`audioreach/module_codec_dma.m4') dnl
include(`audioreach/module_mfc.m4') dnl
include(`util/mixer.m4') dnl

dnl Keep both side microphones at 24 bits until the stream converts to PCM.
AR_SUBGRAPH(1, DEVICE_DAI_ID, SG_IID_START, APM_SG_PERF_MODE_LOW_LATENCY, APM_SUB_GRAPH_DIRECTION_TX, APM_SUB_GRAPH_SID_AUDIO_RECORD)
AR_CONTAINER(1, CONT_IID_START, APM_CONTAINER_TYPE_ID_GC, 8192, APM_CONT_GRAPH_POS_GLOBAL_DEV, APM_PROC_DOMAIN_ID_ADSP)
AR_CONTAINER(2, 0x5123, APM_CONTAINER_TYPE_ID_SC, 4096, APM_CONT_GRAPH_POS_STR_DEV, APM_PROC_DOMAIN_ID_ADSP)
AR_CONTAINER(3, 0x5124, APM_CONTAINER_TYPE_ID_GC, 2048, 0xffffffff, APM_PROC_DOMAIN_ID_ADSP)

AR_MODULE_CODEC_DMA_TX(1, 1, 1, MOD_IID_START, 0, 1, 1, 2, DEVICE_INTF_TYPE, DEVICE_INTF_INDEX, DEVICE_DATA_FORMAT, `DEVICE_NAME', 0x6060)
AR_MODULE_MFC(1, 1, 2, 0x6060, 1, 1, 1, 2, 0x6061)
PIANO_MODULE(adc, 1, 2, 0x1000a020, 0x6061, 1, 1, 0x6062, src, mic)
PIANO_MODULE(iir, 1, 2, 0x07001014, 0x6062, 1, 1, 0x6063, src, mic)
PIANO_MODULE(drc, 1, 2, 0x07001017, 0x6063, 1, 1, 0x6064, src, mic)
PIANO_MODULE(ns, 1, 3, 0x1000a600, 0x6064, 1, 1, NONE_IID, src, mic)

DEVICE_CAPTURE_MIXER(1, `DEVICE_NAME')
SectionGraph."NAME_PREFIX.1 DEVICE_NAME Graph" {
        index "1"
        lines [
                "NAME_PREFIX.codec_dma_tx1, , DEVICE_NAME Capture"
                "NAME_PREFIX.mfc1, , NAME_PREFIX.codec_dma_tx1"
                "NAME_PREFIX.adc, , NAME_PREFIX.mfc1"
                "NAME_PREFIX.iir, , NAME_PREFIX.adc"
                "NAME_PREFIX.drc, , NAME_PREFIX.iir"
                "NAME_PREFIX.ns, , NAME_PREFIX.drc"
        ]
}
