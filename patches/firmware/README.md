# 固件上游补丁

`series.json` 记录补丁顺序和 SHA256。产品构建在固件工作区应用 Mu Basecore、Mu Silicium 和 SimpleInit 的补丁，再复制本项目组件并核对安装后的源码。`mu-basecore/cfb9372/` 包含 USB 主机使用的 U 盘只读补丁。

`apply_firmware_patches.py` 只接受完整可应用或完整已应用的状态。遇到冲突时会报错并保留工作区。标有 `"stage": "product-sec"` 的补丁由 `prepare_product_early_memory.py` 应用到产品专用的 `Sec.c` 和 `Sec.inf` 副本，其他平台继续使用上游的 SEC。

lwext4 的版本和源码包摘要由 [uefi-ext4.json](../../config/uefi-ext4.json) 固定。`prepare_ext4.py` 校验并解压源码包后应用标有 `"stage": "lwext4"` 的补丁，让调用方能收到日志事务提交错误。

原厂 PE 不在这些补丁中，位于 `vendor/piano`；Linux 内核补丁另见 `patches/linux`。生成平台仍由正式模板和组件组装，不将手改生成目录作为维护方式。
