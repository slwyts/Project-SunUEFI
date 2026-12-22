# SPDX-License-Identifier: BSD-3-Clause
dnl PIANO_MODULE(name, subgraph, container, module, instance, inputs, outputs, destination, type, config prefix)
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
        file "$10-$1-config.bin"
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
