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


@AgentServer.custom_action("PartyAddMembers")
class PartyAddMembers(CustomAction):
    """主号已建队时，多开小号、选队并邀请入队；count 为 0 时只保留单人队伍。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        config = context.get_node_data(argv.node_name)["attach"]
        account_count = config["count"]
        if account_count == 0:
            return context.override_pipeline({
                "PartyCloseAlts": {
                    "attach": {
                        "tabs": [],
                    },
                },
            })
        if account_count not in (1, 2):
            return False

        active = context.run_recognition("TempAccountActiveTab", context.tasker.controller.cached_image)
        if context.tasker.stopping or not active or not active.hit:
            return False
        main_x = active.box[0] + active.box[2] // 2

        tabs = []
        for index in range(1, account_count + 1):
            login = context.clone()
            logged_in = login.run_task("PartyOpenAltAccount", {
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
            if ready.name != "PartyAltAccountReady" or not ready.completed or not ready.recognition:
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

            # 先记录标签，后续步骤失败时解散流程仍能关闭它。
            tabs.append({
                "x": alt_x,
                "before": before,
                "after": after,
            })
            if not context.override_pipeline({
                "PartyCloseAlts": {
                    "attach": {
                        "tabs": tabs,
                    },
                },
            }):
                return False

            team = config[f"team_{index}"]
            if team:
                selected = login.run_task("PartyAltSetTeam", {
                    "PartyAltSetTeam": {
                        "action": {
                            "param": {
                                "custom_action_param": team,
                            },
                        },
                    },
                })
                if context.tasker.stopping or not selected or not selected.nodes:
                    return False
                if selected.nodes[-1].name != "PartyAltSetTeam" or not selected.nodes[-1].completed:
                    return False

            if not switch_game_tab(context, main_x):
                return False

        # 好友列表打开后不会刷新在线状态，等所有小号登录后再打开。
        for index in range(1, account_count + 1):
            invite = context.run_task("PartyInviteFriend", {
                "PartyTypeFriendName": {
                    "action": {
                        "param": {
                            "input_text": config[f"role_{index}"],
                        },
                    },
                },
            })
            if context.tasker.stopping or not invite or not invite.nodes:
                return False
            if invite.nodes[-1].name != "PartyFriendInviteSent" or not invite.nodes[-1].completed:
                return False

        for tab in tabs:
            if not switch_game_tab(context, tab["x"]):
                return False
            joined = context.run_task("PartyWaitInvite")
            if context.tasker.stopping or not joined or not joined.nodes:
                return False
            if joined.nodes[-1].name != "PartyAltJoined" or not joined.nodes[-1].completed:
                return False

        return switch_game_tab(context, main_x)


@AgentServer.custom_action("PartyCloseAlts")
class PartyCloseAlts(CustomAction):
    """按本次组队记录的标签倒序关闭小号；没有小号时直接成功。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        tabs = context.get_node_data(argv.node_name)["attach"]["tabs"]
        for tab in reversed(tabs):
            x, y, w, h = tab["after"]
            # 与 TempAccountCloseTab 的识别框取同一个中心点。
            close_x = x - 26 + (w - 36) // 2
            close_y = y + 3 + h // 2
            target = [close_x, close_y, 1, 1]
            closed = context.run_task("PartyCloseAltTab", {
                "PartyAltTabStillOpen": {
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
                "PartyHoverAltClose": {
                    "action": {
                        "param": {
                            "target": target,
                        },
                    },
                },
                "PartyClickAltClose": {
                    "recognition": {
                        "param": {
                            "roi": [close_x - 4, close_y - 4, 9, 9],
                        },
                    },
                    "action": {
                        "param": {
                            "target": target,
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
