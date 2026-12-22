# 网站模块发布

网站 1.8.21 起。HTTP 鉴权、路由、页面、数据库连接和事务继续由主站负责。业务数据没有复制或迁移。

| 目录（app/components 下） | 边界 | 运行方式 |
|---|---|---|
| payments | 账期、延期、停用、已准备和已完成行筛选 | 同进程，沿用调用方的 SQLite 连接 |
| customers | 客户启停状态读写 | 同进程，沿用调用方的 SQLite 连接 |
| images | 业务流程图片校验、去元数据、转 WebP | 独立 Python 环境，每次请求启动短进程 |
| recipes | 菜谱 PDF 渲染 | 独立 Python 环境和中文字体，每次请求启动短进程 |

四个目录分别按 Git 树摘要发布。只更新上述模块及文档、测试时，deploy.sh 不重启网站。脚本先构建并自检，再切换每个模块的符号链接。下一次调用读取新版本。域模块接口版本为 1，修改接口须连同主站发布。跨模块事务和路由更改仍走主站发布。模块代码在同一仓库中受信任，渲染进程使用精简环境与超时，未提供操作系统级沙箱。

主站 requirements.txt 独立审计。渲染模块改动、打包、调用接口或部署逻辑改动时，在发布前审计相应依赖。另有每日和 main 推送时执行的独立审计。开发环境按需安装 app/components/images/requirements.txt 和 app/components/recipes/requirements.txt。完整回归仍验证两项功能。

生产目录 .venv/chen-components 下保留历史版本。查看模块的符号链接和 .digest 即可核验版本。如需回退，在站点根目录执行 bash scripts/release_components.sh rollback images，其他模块可替换最后一项。仅在存在上个版本时有效。再次执行会切回。随后应在 Git 中回退对应改动，避免下次发布恢复目标版本。首次安装没有历史模块，需要回退整站并恢复旧依赖。
