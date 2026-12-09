from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from login.server_session import clear_server_session


def switch_game_tab(context: Context, tab_x: int) -> bool:
    """先移动到保存的位置，再单击并等待对应标签的白底。"""
    target = [tab_x, 16, 1, 1]
    overrides = {
        "TempAccountSwitchTab": {
            "action": {
                "param": {
                    "target": target,
                },
            },
        },
        "TempAccountClickTab": {
            "action": {
                "param": {
                    "target": target,
                },
            },
        },
        "TempAccountActiveTab": {
            "recognition": {
                "param": {
                    "roi": [tab_x - 9, 23, 18, 2],
                    "count": 16,
                },
            },
        },
    }
    detail = context.run_task("TempAccountSwitchTab", overrides)
    if context.tasker.stopping or not detail or not detail.nodes:
        return False
    last = detail.nodes[-1]
    return last.name == "TempAccountActiveTab" and last.completed


@AgentServer.custom_action("BossPrepareAltAccounts")
class BossPrepareAltAccounts(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        config = context.get_node_data(argv.node_name)["attach"]
        account_count = config["count"]
        if account_count not in (1, 2):
            return False

        main_x = argv.box[0] + argv.box[2] // 2
        tabs = []
        for index in range(1, account_count + 1):
            login = context.clone()
            logged_in = login.run_task("BossOpenAltAccount", {
                "TempAccountDialog": {
                    "attach": {
                        "uin": config[f"uin_{index}"],
                    },
                },
                "SetServerRegion": {
                    "recognition": {
                        "param": {
                            "custom_recognition_param": config[f"region_{index}"],
                        },
                    },
                },
                "ParseServer": {
                    "recognition": {
                        "param": {
                            "custom_recognition_param": config[f"server_{index}"],
                        },
                    },
                },
                "GetNextServer": {
                    "timeout": 60000,
                    "next": ["ReChooseServer"],
                },
            })
            if logged_in:
                clear_server_session(logged_in.task_id)
            if context.tasker.stopping or not logged_in or not logged_in.nodes:
                return False
            ready = logged_in.nodes[-1]
            if ready.name != "BossAltAccountReady" or not ready.completed or not ready.recognition:
                return False

            buttons = {
                node.name: list(node.recognition.box)
                for node in logged_in.nodes
                if node.name in ("TempAccountOpenMulti", "TempAccountTabOpened")
                and node.recognition and node.recognition.hit
            }
            if len(buttons) != 2:
                return False
            before = buttons["TempAccountOpenMulti"]
            after = buttons["TempAccountTabOpened"]
            alt_x = ready.recognition.box[0] + ready.recognition.box[2] // 2
            if not before[0] < alt_x < after[0]:
                return False

            selected = login.run_task("BossSetTeam", {
                "BossSetTeam": {
                    "action": {
                        "param": {
                            "custom_action_param": config[f"team_{index}"],
                        },
                    },
                    "next": [],
                },
            })
            if context.tasker.stopping or not selected or not selected.nodes:
                return False
            if selected.nodes[-1].name != "BossSetTeam" or not selected.nodes[-1].completed:
                return False

            tabs.append({
                "x": alt_x,
                "before": before,
                "after": after,
            })

            if not switch_game_tab(context, main_x):
                return False

        # 好友列表打开后不会刷新在线状态，等所有小号登录后再打开。
        for index in range(1, account_count + 1):
            invite = context.run_task("BossInviteFriend", {
                "BossTypeFriendName": {
                    "action": {
                        "param": {
                            "input_text": config[f"role_{index}"],
                        },
                    },
                },
            })
            if context.tasker.stopping or not invite or not invite.nodes:
                return False
            if invite.nodes[-1].name != "BossFriendInviteSent" or not invite.nodes[-1].completed:
                return False

        for tab in tabs:
            if not switch_game_tab(context, tab["x"]):
                return False
            joined = context.run_task("BossWaitPartyInvite")
            if context.tasker.stopping or not joined or not joined.nodes:
                return False
            if joined.nodes[-1].name != "BossAltJoined" or not joined.nodes[-1].completed:
                return False

        if not switch_game_tab(context, main_x):
            return False

        # 挑战在同一任务中运行，按这次多开记录倒序关闭。
        return context.override_pipeline({
            "BossCloseAltAccounts": {
                "attach": {
                    "tabs": tabs,
                },
            },
        })


@AgentServer.custom_action("BossCloseAltAccounts")
class BossCloseAltAccounts(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        tabs = context.get_node_data(argv.node_name)["attach"]["tabs"]
        if not tabs:
            return False
        for tab in reversed(tabs):
            closed = context.run_task("BossCloseAltTab", {
                "BossAltTabStillOpen": {
                    "recognition": {
                        "param": {
                            "roi": tab["after"],
                        },
                    },
                },
                "TempAccountCloseTab": {
                    "recognition": {
                        "param": {
                            "roi": tab["after"],
                        },
                    },
                },
                "TempAccountTabClosed": {
                    "recognition": {
                        "param": {
                            "roi": tab["before"],
                        },
                    },
                },
            })
            if context.tasker.stopping or not closed or not closed.nodes:
                return False
            if closed.nodes[-1].name != "TempAccountTabClosed" or not closed.nodes[-1].completed:
                return False
        return True
