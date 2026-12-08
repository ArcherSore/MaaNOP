"""独立进程：在大厅的「游戏多开登录窗口」里点击目标 QQ 的头像。

AgentServer 里不能创建控制器（MaaAgentServer 未实现 MaaWin32ControllerCreate），
所以对话框这个另一个窗口由普通模式的 maafw 在本进程处理，选号流程在 TempAccount.json 的 TempDialog* 节点。
退出码：0 已点击目标头像；3 列表里没有该号；1 其他失败。
"""
import sys
import time
from pathlib import Path

from maa.controller import Win32Controller
from maa.custom_action import CustomAction
from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from login.compare_account import CompareAccount  # noqa: E402

DIALOG_WAIT_SECONDS = 10  # 等待多开窗口出现的上限
MAX_SCROLLS = 50


class ScanAccounts(CustomAction):
    def __init__(self, uin):
        super().__init__()
        self.uin = uin
        self.seen = []
        self.match = None
        self.not_listed = False

    def run(self, context, argv):
        for page in range(MAX_SCROLLS + 1):
            frame = context.tasker.controller.post_screencap().wait().get()
            if context.tasker.stopping or frame is None:
                return False
            badges = context.run_recognition("TempDialogAvatarBadge", frame)
            if context.tasker.stopping or not badges or not badges.hit:
                return False

            boxes = sorted(tuple(result.box) for result in badges.filtered_results)
            boxes = [box for box in boxes if 30 <= box[2] <= 55 and 28 <= box[3] <= 50]
            if not boxes:
                print("未定位到头像的 QQ 徽标")
                return False

            # 翻一次只露出最右边的新头像，前面的已经查过。
            for x, y, width, height in (boxes if page == 0 else boxes[-1:]):
                center_x, center_y = x + width // 2, y + height // 2
                # 徽标在头像右下角，号码行在头像下方。
                number_roi = [center_x - 137, center_y + 30, 170, 48]
                probe = context.run_task(
                    "TempDialogProbe",
                    {
                        "TempDialogProbe": {
                            "recognition": {
                                "param": {
                                    "roi": number_roi,
                                },
                            },
                        },
                        "TempDialogAccountMatch": {
                            "recognition": {
                                "param": {
                                    "custom_recognition_param": {
                                        "uin": self.uin,
                                        "source": "TempDialogReadNumber",
                                        "threshold": 0.85,
                                    },
                                },
                            },
                        },
                    },
                )
                if context.tasker.stopping or not probe or not probe.status.succeeded:
                    return False
                read_node = next(node for node in probe.nodes if node.name == "TempDialogReadNumber")
                ocr = read_node.recognition.best_result.sub_results[0]
                self.seen.append(ocr.best_result.text.strip() if ocr.hit and ocr.best_result else None)
                if probe.nodes[-1].name == "TempDialogAccountMatch":
                    self.match = probe.nodes[-1].recognition.best_result.detail
                    return True

            if page == MAX_SCROLLS:
                break
            advanced = context.run_task("TempDialogAfterSlots")
            if context.tasker.stopping or not advanced or not advanced.status.succeeded:
                return False
            if advanced.nodes[-1].name == "TempDialogNotListed":
                self.not_listed = all(number is not None for number in self.seen)
                return False
        return False


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    uin = sys.argv[1]
    # 与 Agent 进程分开写日志，避免两个进程写同一个 maafw.log。
    Tasker.set_log_dir("./debug/temp_dialog")
    Tasker.set_save_on_error(True)

    started = time.monotonic()
    deadline = started + DIALOG_WAIT_SECONDS
    while not (window := next((w for w in Toolkit.find_desktop_windows()
                               if w.class_name == "GRootViewClass" and w.window_name == "游戏多开登录窗口"), None)):
        if time.monotonic() > deadline:
            print(f"没有出现游戏多开登录窗口（等了 {DIALOG_WAIT_SECONDS} 秒）")
            return 1
        time.sleep(0.1)
    print(f"多开窗口 hwnd={window.hwnd}，{time.monotonic() - started:.1f} 秒后出现")

    # 对话框必须用 PrintWindow：默认的后台截图在这个窗口上返回旧帧。
    controller = Win32Controller(
        window.hwnd,
        MaaWin32ScreencapMethodEnum.PrintWindow,
        MaaWin32InputMethodEnum.Seize,
        MaaWin32InputMethodEnum.Seize,
    )
    if not controller.post_connection().wait().succeeded:
        print("绑定对话框窗口失败")
        return 1

    # 发布包是 <根>/resource，开发目录是 <根>/assets/resource。
    root = Path(__file__).resolve().parents[2]
    bundle = next(path for path in (root / "resource", root / "assets" / "resource") if path.is_dir())
    resource = Resource()
    if not resource.post_bundle(bundle).wait().succeeded:
        print("加载资源包失败")
        return 1
    scanner = ScanAccounts(uin)
    if not resource.register_custom_recognition("CompareWebAccount", CompareAccount()):
        print("注册 QQ 号比较失败")
        return 1
    if not resource.register_custom_action("TempDialogScanAccounts", scanner):
        print("注册选号动作失败")
        return 1

    tasker = Tasker()
    if not tasker.bind(resource, controller):
        print("绑定 Tasker 失败")
        return 1
    job = tasker.post_task("TempDialogStart").wait()
    detail = job.get()
    nodes = detail.nodes if detail else []
    print("路径：", " → ".join(node.name for node in nodes))

    # 读到的号码按顺序列出，找不到号或点错号时先看这里（OCR 误读、号码相近会误匹配）。
    print("读到的号码：", "、".join(number or "（未读到）" for number in scanner.seen) or "无")

    if job.succeeded and scanner.match:
        compare = scanner.match
        print(f"命中 {compare['uin']}，与 {uin} 相似度 {compare['similarity']:.2f}")
        return 0
    return 3 if scanner.not_listed else 1


if __name__ == "__main__":
    sys.exit(main())
