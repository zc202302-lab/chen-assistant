# 推诿质检（独立模块）

网站入口：`/quality-inspection`。主站仅添加左侧导航链接及 HTTP 转发。质检服务独立进程、账户、会话、数据库、密钥和文件目录；不导入主站业务模块，不访问主站数据、提醒、文件节点及 Windows 助手。

## 数据流

1. 网站保存筛选条件、模型设置和启用规则，创建质检任务或每日计划。
2. Windows 执行端通过出站 HTTPS 领取任务，在自己的 Chrome 用户目录登录质检平台。
3. 沿用平台原有采集逻辑：搜索刷新列表，遍历命中规则，定位服务边界，读取平台转录，取得平台原声分片并合并。触发前后分钟数可自由设置，仍限制在当前服务内并保留完整语句。
4. 执行端调用 DeepSeek / 移动云 GLM；分析对话内容、触发词指代及推诿倾向。已有规则优先参考，无适用规则时自主初筛。模型建议供人工复核。
5. 文字、报告、录音清单先持久化到执行电脑，再上传质检网站。录音逐文件校验 SHA-256；上传失败会保留同一任务及材料，恢复后重传，完成上传前不报成功。
6. 网站可听原声、点文字定位、查看证据、保存复核原因、将原因加入规则、按当前设置重新分析、导出单条材料及批量删除。

## 服务器

在已部署晨的助手的 Linux 上，主部署脚本最后调用 `bash quality_inspection/deploy/install.sh`。需要 Python 3.11+、venv、systemd 和首次下载依赖的网络。

- 服务：`chen-quality-inspection.service`，用户 `chenquality`
- 监听：仅 `127.0.0.1:8121`，主站转发精确命名空间
- 程序及独立依赖：`/opt/chen-quality-inspection/`
- 数据库：`/var/lib/chen-quality-inspection/quality.sqlite3`
- 全部录音：`/var/lib/chen-quality-inspection/recordings/<记录ID>/original.wav`
- 密钥、导出、日志、临时材料：同一私有根目录的 `keys/ exports/ logs/ tmp/`
- systemd 限制：450MB 内存、50% CPU、仅私有数据目录可写

首次访问需用一次性初始化码建立独立账号。普通部署在私有 `keys/setup-code` 生成随机码。本次受控部署使用 `deploy/bootstrap.sha256` 中的随机初始化码摘要，原码及随机网站密码仅以 Windows DPAPI 加密保存在部署电脑 `%LOCALAPPDATA%/ChenQualityInspection/deployment-bootstrap.json`。摘要不是登录密码，完成初始化后旧码失效。不要将原码、密码、平台凭证或录音提交仓库。

若已有前置网关上传限制，需为 `/quality-inspection/agent/audio` 允许至少 200MB 请求；主站转发采用流式传输。公网必须使用 HTTPS。质检服务不可用时此入口返回503，既有页面不受该服务状态影响。

## 执行电脑

首次运行 `安装执行端.cmd`（64位 Python 3.12+，电脑已安装 Chrome）。随后在网站“执行电脑”创建连接码，运行 `连接设置.cmd` 填写网站及连接码，再运行 `启动质检执行端.cmd`。浏览器会持续复用，使用专属用户目录，无远程调试“允许”对话框。

执行端数据默认全部位于 `%LOCALAPPDATA%/ChenQualityInspection/`：`config/ runtime/ outputs/ jobs/ outbox/ browser-profile/`。连接码、模型 Key 和平台密码使用 Windows DPAPI 加密。原客服系统目录不参与运行，既有结果不会自动导入。

每日任务由服务器按北京时间创建，默认查询前一天；电脑关机时任务排队。执行端必须运行在已登录的 Windows 用户桌面中（Chrome 可见），不是无人登录的系统服务。网站端可远程操作，但电脑离线时不能采集。

批量删除会删除网站上所选质检编号的所有服务和录音，并排队清理原执行电脑的同编号材料；电脑离线时清理等待连接，需在任务记录确认“删除材料”完成。既有客户端数据不在删除范围。下载到用户电脑的导出包由用户自行管理。

## 验证与维护

`python -m unittest discover -s quality_inspection/tests -v`

覆盖独立认证、CSRF、凭证加密、租约、重复上传、SHA校验、Range播放、原始时间定位、平台多规则参数、每日任务幂等、批量删除及传输隔离。

备份须单独保存整个私有数据根（含数据库和 `keys/data.key`），且与主站备份分开。数据库备份应使用 SQLite backup 接口或停止质检服务后复制。恢复时权限归 `chenquality`。升级仅替换独立程序并重启该服务；卸载停止该服务并移除入口与转发，数据可独立保留。
