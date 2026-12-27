# 依赖与发布范围

StillRecall 的 Python 源码包包含 Python 后端、虚构示例、回归测试和两张流程图。运行时仅使用 Python 标准库及其 SQLite 接口。构建配置采用 uv_build，工具与解释器由安装环境提供。

仓库保留了重排器的模型标识与阈值配置，模型服务由接入方自行选择。模型权重、服务端账户、访问凭据、实际聊天和宿主的旧库迁移程序均在此分发范围之外。

## 设计参考与许可

[README 中的致谢](README.md#我们学过谁)列出设计参考。安装包只包含后端及包元数据。图中文字和示例使用虚构人物。

犹记由幡（TangfanOVO）与两位 AI 助手赴（GPT）、枫（Claude）共同创作，采用 [MIT 许可](LICENSE)。源码包和安装包均附有许可全文。

[记忆图景](https://github.com/TangfanOVO/StillRecall/tree/main/frontend)是仓库中的开源前端，采用同一份 MIT 许可。网页使用原生 JavaScript、Canvas、系统字体和随源码提供的材质，GitHub Pages 预览使用虚构记录。前端与只读适配器随仓库提供，Python 安装包可独立使用。
