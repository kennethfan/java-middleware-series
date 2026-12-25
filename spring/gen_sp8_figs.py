#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP8 内容配图（手机版）：事务传播行为。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-事务传播-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · 事务传播：入口 → 挂起恢复 → savepoint",
                  "事务传播与挂起恢复",
                  ["Spring 6.2.19 · Propagation · REQUIRED/REQUIRES_NEW/NESTED",
                   "七种传播 → 资源/同步挂起 → savepoint/rollback-only"])
    y = section(b, y, "① getTransaction 入口", SPRING)
    y = step(b, y, "检查", "doGetTransaction→isExistingTransaction？", SPRING)
    y = step(b, y, "新事务", "MANDATORY 无→抛；REQUIRED/NEW/NESTED→新建", SPRING)
    y = step(b, y, "空事务", "SUPPORTS/NOT_SUPPORTED/NEVER 无现有→空 status", SPRING)
    y = step(b, y, "超时", "timeout<-1→InvalidTimeoutException", SPRING, arrow_next=False)

    y = section(b, y, "② 七种传播行为", TEAL)
    y = step(b, y, "REQUIRED", "有→参与；无→新建；内层失败标全局 rollback-only", TEAL)
    y = step(b, y, "SUPPORTS", "有→参与；无→空事务", TEAL)
    y = step(b, y, "MANDATORY", "无现有事务→IllegalTransactionStateException", TEAL)
    y = step(b, y, "REQUIRES_NEW", "suspend 外层→新建独立事务", TEAL)
    y = step(b, y, "NOT_SUPPORTED", "suspend 外层→空事务", TEAL)
    y = step(b, y, "NEVER", "有现有事务→IllegalTransactionStateException", TEAL)
    y = step(b, y, "NESTED", "有现有→savepoint/嵌套 begin；无现有→新建", TEAL, arrow_next=False)

    y = section(b, y, "③ 挂起与恢复", AMBER)
    y = step(b, y, "suspend", "doSuspendSynchronization+clear；doSuspend(tx)", AMBER)
    y = step(b, y, "holder", "SuspendedResourcesHolder：resources/sync/name/flags", AMBER)
    y = step(b, y, "resume", "doResume→恢复特征→init+resume+register", AMBER)
    y = step(b, y, "资源", "DataSource unbind/bind；REQUIRES_NEW 占第二连接", AMBER)
    y = step(b, y, "顺序", "内层 afterCompletion→cleanup→resume 外层", AMBER)
    y = step(b, y, "失败", "doBegin 失败→resumeAfterBeginException", AMBER, arrow_next=False)

    y = section(b, y, "④ NESTED 与 savepoint", PURPLE)
    y = step(b, y, "条件", "nestedAllowed + useSavepointForNested", PURPLE)
    y = step(b, y, "状态", "newTransaction=false, newSynchronization=false, nested=true", PURPLE)
    y = step(b, y, "创建", "createAndHoldSavepoint→triggerSavepoint", PURPLE)
    y = step(b, y, "提交", "releaseHeldSavepoint（不 doCommit）", PURPLE)
    y = step(b, y, "回滚", "rollbackToHeldSavepoint→rollback+release；resetRollbackOnly", PURPLE)
    y = step(b, y, "无 savepoint", "JTA useSavepoint=false→doBegin 嵌套；不支持→异常", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 回滚/提交与开关", TEAL)
    y = step(b, y, "commit", "completed 检查；local/global rollbackOnly→processRollback", TEAL)
    y = step(b, y, "processCommit", "before→beforeCompletion→savepoint/doCommit→cleanup", TEAL)
    y = step(b, y, "processRollback", "beforeCompletion→savepoint/doRollback/doSetRollbackOnly", TEAL)
    y = step(b, y, "rollback-only", "参与失败→doSetRollbackOnly；外层→UnexpectedRollback", TEAL)
    y = step(b, y, "failEarly", "failEarlyOnGlobalRollbackOnly=true→内层提前报错", TEAL)
    y = step(b, y, "validate", "validateExisting：隔离/只读不兼容→异常", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "REQUIRED 内层失败→外层 UnexpectedRollbackException",
        "REQUIRES_NEW 挂起外层；连接池需第二连接",
        "NESTED savepoint 回滚；外层可继续",
        "NEVER 有现有/MANDATORY 无现有→异常",
        "TransactionStatus 一次性；completed 后再用抛异常",
        "SP9：Spring MVC 请求处理",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 事务传播行为的分派流程",
                  "现有事务？七种传播怎么走",
                  ["输入：当前线程事务状态 + 本次传播定义",
                   "输出：新建/参与/空事务/异常；6.2.19"])
    y = section(b, y, "① 入口：先看有没有现有事务", SPRING)
    y = step(b, y, "getTransaction", "doGetTransaction→isExistingTransaction", SPRING)
    y = step(b, y, "existing", "handleExistingTransaction：按传播分支", SPRING)
    y = step(b, y, "none", "timeout/MANDATORY/suspend(null)/空事务", SPRING, arrow_next=False)

    y = section(b, y, "② 有现有事务", TEAL)
    y = step(b, y, "REQUIRED", "参与；失败标 global rollback-only", TEAL)
    y = step(b, y, "SUPPORTS/MANDATORY", "参与现有事务（MANDATORY 无现有才报错）", TEAL)
    y = step(b, y, "REQUIRES_NEW", "suspend 外层→startTransaction 新独立事务", TEAL)
    y = step(b, y, "NOT_SUPPORTED", "suspend 外层→空事务", TEAL)
    y = step(b, y, "NEVER", "抛 IllegalTransactionStateException", TEAL)
    y = step(b, y, "NESTED", "savepoint（允许时）或 JTA 嵌套 begin", TEAL, arrow_next=False)

    y = section(b, y, "③ 无现有事务", AMBER)
    y = step(b, y, "REQUIRED/REQUIRES_NEW/NESTED", "suspend(null)→startTransaction 新事务", AMBER)
    y = step(b, y, "SUPPORTS/NOT_SUPPORTED/NEVER", "空事务（可能开启同步）", AMBER)
    y = step(b, y, "MANDATORY", "抛 IllegalTransactionStateException", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与边界", PURPLE)
    y = rows_card(b, y, [
        ("NESTED 无现有", "按新事务处理，不建 savepoint"),
        ("REQUIRES_NEW 连接", "外层连接仍占，内层再取一条"),
        ("NESTED 失败", "回滚 savepoint，外层可继续"),
        ("同步挂起", "suspend 挂起 sync/resources；resume 反向恢复"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "默认：参与失败标全局回滚；隔离/只读校验关闭。",
        "传播只在经代理进入 TransactionInterceptor 时生效（自调用无效）。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 事务状态、挂起恢复与 rollback-only 边界",
                  "状态、挂起与回滚决策",
                  ["状态：无事务→新事务/参与/NESTED→completed",
                   "6.2.19 · local/global rollback-only、UnexpectedRollbackException"])
    y = section(b, y, "① 事务状态与挂起", SPRING)
    y = step(b, y, "新事务", "newTransaction=true；begin 后连接/同步绑定", SPRING)
    y = step(b, y, "参与事务", "失败可标 global rollback-only", SPRING)
    y = step(b, y, "NESTED", "newTransaction=false；savepoint 记录", SPRING)
    y = step(b, y, "空事务", "transaction=null、isNewTransaction=false", SPRING)
    y = step(b, y, "挂起", "suspend→SuspendedResourcesHolder；resume 反向恢复", SPRING)
    y = step(b, y, "completed", "setCompleted；再 commit/rollback 抛异常", SPRING, arrow_next=False)

    y = section(b, y, "② 回滚决策", TEAL)
    y = rows_card(b, y, [
        ("local", "status.setRollbackOnly()：仅当前 status"),
        ("global", "底层 SmartTransactionObject/ConnectionHolder 标记"),
        ("参与失败", "globalRollbackOnParticipationFailure=true→doSetRollbackOnly"),
        ("外层提交", "global→processRollback(true)→UnexpectedRollbackException"),
        ("NESTED 回滚", "rollbackToHeldSavepoint+resetRollbackOnly；外层继续"),
        ("REQUIRES_NEW", "独立事务；内层失败不影响外层（但占连接）"),
    ], color=TEAL)

    y = section(b, y, "③ 失败与边界", AMBER)
    y = rows_card(b, y, [
        ("NESTED 不可用", "manager 不允许/驱动不支持/外层 rollback-only"),
        ("validate=true", "隔离不匹配/内层非只读外层只读→异常"),
        ("failEarly", "参与边界提前发现 global rollback-only"),
        ("savepoint 提交", "NESTED 提交 release，不 doCommit"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "不变量：外层连接/同步在 REQUIRES_NEW 期间被挂起而非释放；",
        "rollback-only 是事务级标记，catch 异常不会清除。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp8-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-propagation.png", FIG_DIR / "web" / "fig1-propagation.jpg")

    svg_path2 = Path("/tmp/spring-sp8-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-propagation-flow.png", FIG_DIR / "web" / "fig2-propagation-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp8-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-propagation-boundary.png", FIG_DIR / "web" / "fig3-propagation-boundary.jpg")
