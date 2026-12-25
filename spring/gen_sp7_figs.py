#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP7 内容配图（手机版）：事务管理。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-事务管理-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · 事务管理：开启、属性、拦截器、管理器模板与同步",
                  "事务管理与 PlatformTransactionManager",
                  ["Spring 6.2.19 · @EnableTransactionManagement · TransactionInterceptor",
                   "代理 → TransactionInterceptor → getTransaction/commit/rollback"])
    y = section(b, y, "① 开启与注册", SPRING)
    y = step(b, y, "注解", "@EnableTransactionManagement→Selector", SPRING)
    y = step(b, y, "PROXY", "AutoProxyRegistrar + ProxyTxConfig", SPRING)
    y = step(b, y, "Bean", "transactionAttributeSource／Interceptor／Advisor", SPRING)
    y = step(b, y, "6.2", "rollbackOn=RUNTIME；ALL_EXCEPTIONS 加默认全回滚", SPRING)
    y = step(b, y, "模式", "PROXY/AspectJ；AspectJ 需 spring-aspects/织入", SPRING, arrow_next=False)

    y = section(b, y, "② @Transactional 属性", TEAL)
    y = step(b, y, "注解", "value/transactionManager、propagation、isolation、timeout", TEAL)
    y = step(b, y, "解析", "Parser→RuleBasedTransactionAttribute", TEAL)
    y = step(b, y, "规则", "rollbackFor/noRollbackFor；最浅规则胜；默认 Runtime/Error", TEAL)
    y = step(b, y, "查找", "方法优先→目标类类级→接口；MethodClassKey 缓存", TEAL)
    y = step(b, y, "切点", "Pointcut：hasTransactionAttribute", TEAL)
    y = step(b, y, "6.0/6.2", "Enable 用 AnnotationTxAttributeSource(false)", TEAL, arrow_next=False)

    y = section(b, y, "③ TransactionInterceptor", AMBER)
    y = step(b, y, "入口", "invoke→AopUtils.getTargetClass→invokeWithinTransaction", AMBER)
    y = step(b, y, "准备", "getTransactionAttribute；determineTransactionManager", AMBER)
    y = step(b, y, "开始", "createTransactionIfNecessary→tm.getTransaction→TransactionInfo", AMBER)
    y = step(b, y, "调用", "proceedWithInvocation；异常→completeAfterThrowing", AMBER)
    y = step(b, y, "结束", "正常→commit；Future/Vavr→rollbackOnly；finally cleanup", AMBER)
    y = step(b, y, "栈", "TransactionInfo ThreadLocal；currentTransactionStatus", AMBER, arrow_next=False)

    y = section(b, y, "④ PlatformTransactionManager", PURPLE)
    y = step(b, y, "接口", "getTransaction(definition)/commit(status)/rollback(status)", PURPLE)
    y = step(b, y, "模板", "AbstractPlatformTransactionManager：final 模板方法", PURPLE)
    y = step(b, y, "新事务", "startTransaction→doBegin→prepareSynchronization", PURPLE)
    y = step(b, y, "传播", "handleExisting：REQUIRED/REQUIRES_NEW/NESTED", PURPLE)
    y = step(b, y, "提交", "processCommit：before→doCommit→after→cleanup", PURPLE)
    y = step(b, y, "回滚", "processRollback；UnexpectedRollbackException(rollback-only)", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 同步与资源", TEAL)
    y = step(b, y, "线程", "TSM ThreadLocal：resources/sync/name/readOnly/isolation", TEAL)
    y = step(b, y, "资源", "bindResource(dataSource,ConnectionHolder)；重复抛异常", TEAL)
    y = step(b, y, "回调", "beforeCommit→beforeCompletion→commit→afterCommit", TEAL)
    y = step(b, y, "异常", "beforeCommit→rollback；afterCommit 异常传播但已提交", TEAL)
    y = step(b, y, "DataSource", "doBegin setAutoCommit(false)+bind；cleanup 恢复", TEAL)
    y = step(b, y, "提醒", "不跨线程；afterCommit 写库需 REQUIRES_NEW", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 易错与边界", SPRING)
    y = card(b, y, [
        "自调用/private/static/final 不生效",
        "protected 6.0+（Enable+CGLIB）可生效",
        "默认仅 RuntimeException/Error 回滚",
        "checked exception 需 rollbackFor",
        "内层 REQUIRED 标记 rollback-only",
        "外层提交→UnexpectedRollback",
        "afterCommit 已提交；afterCompletion 只记日志",
        "TransactionStatus 一次性；再调 commit/rollback 抛异常",
        "SP8：传播行为与挂起/恢复/savepoint",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次 @Transactional 方法调用的端到端流程",
                  "代理 → 解析属性 → 事务模板 → 提交/回滚",
                  ["输入：代理调用 + @Transactional 属性；输出：提交/回滚/异常",
                   "6.2.19 · 无属性/无 manager 时跳过事务，目标仍执行"])
    y = section(b, y, "① 进入拦截器", SPRING)
    y = step(b, y, "invoke", "TransactionInterceptor→invokeWithinTransaction", SPRING)
    y = step(b, y, "txAttr", "TransactionAttributeSource：方法→类级→接口回退", SPRING)
    y = step(b, y, "manager", "determineTransactionManager：qualifier/类型/默认", SPRING, arrow_next=False)

    y = section(b, y, "② 开启、调用与收尾", TEAL)
    y = step(b, y, "getTx", "tm.getTransaction(txAttr)：新建/参与/空事务", TEAL)
    y = step(b, y, "bind", "TransactionInfo.bindToThread：保存上一层", TEAL)
    y = step(b, y, "target", "invocation.proceedWithInvocation()", TEAL)
    y = step(b, y, "cleanup", "finally cleanupTransactionInfo 恢复线程栈", TEAL, arrow_next=False)

    y = section(b, y, "③ 结束与分支", AMBER)
    y = step(b, y, "rollback", "异常→rollbackOn→rollback，重抛原异常", AMBER)
    y = step(b, y, "commit", "正常→commitTransactionAfterReturning", AMBER)
    y = step(b, y, "future", "Future 已完成/Vavr Try 失败→rollbackOnly", AMBER)
    y = step(b, y, "output", "返回值；UnexpectedRollbackException 等", AMBER, arrow_next=False)

    y = section(b, y, "④ 跳过与失败", PURPLE)
    y = rows_card(b, y, [
        ("无 txAttr", "仍压入空 TransactionInfo；目标照常执行"),
        ("无 manager", "debug 日志跳过事务；目标照常执行"),
        ("rollbackOnly", "外层提交→processRollback+UnexpectedRollbackException"),
        ("reactive", "返回类型不支持→IllegalStateException"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "TransactionInfo 始终在线程栈；回滚由 rollbackOn/status 决定。",
        "自调用不进入代理，因此事务失效（SP5）。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 事务状态、回滚判定与同步回调边界",
                  "提交还是回滚：状态与回调",
                  ["判定：异常规则→rollbackOn；status 的 local/global rollbackOnly",
                   "6.2.19 · 回调：beforeCommit→beforeCompletion→提交/回滚→afterCommit"])
    y = section(b, y, "① 提交/回滚决策", SPRING)
    y = step(b, y, "新事务", "doBegin→TransactionStatus(newTransaction=true)", SPRING)
    y = step(b, y, "参与事务", "handleExisting；失败标记 global rollback-only", SPRING)
    y = step(b, y, "异常规则", "rollbackOn：最浅规则胜；默认 RuntimeException/Error", SPRING)
    y = step(b, y, "提交入口", "commit：local/global rollbackOnly→processRollback", SPRING)
    y = step(b, y, "正常提交", "processCommit：释放 savepoint/doCommit→afterCommit", SPRING)
    y = step(b, y, "失败提交", "global rollback-only→UnexpectedRollbackException", SPRING, arrow_next=False)

    y = section(b, y, "② 同步回调顺序与异常边界", TEAL)
    y = step(b, y, "beforeCommit", "flush/提交前动作；异常→回滚", TEAL)
    y = step(b, y, "beforeCompletion", "即使 beforeCommit 抛也执行；异常只记日志", TEAL)
    y = step(b, y, "commit/rollback", "物理提交或回滚；此时回调不能改变结果", TEAL)
    y = step(b, y, "afterCommit", "已提交；异常传播但无法回滚；写库需 REQUIRES_NEW", TEAL)
    y = step(b, y, "afterCompletion", "status=0/1/2；异常只记日志", TEAL, arrow_next=False)

    y = section(b, y, "③ 资源与传播边界", AMBER)
    y = rows_card(b, y, [
        ("ThreadLocal", "resources/synchronizations/TransactionInfo 不跨线程"),
        ("clear()", "清同步与特征，不清 resources；manager 负责解绑"),
        ("bindResource", "同 key 重复绑定→IllegalStateException"),
        ("REQUIRES_NEW", "挂起外层并新建；占两份连接"),
        ("NESTED", "savepoint，不新连接；需允许"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "不变量：status 只能使用一次；afterCommit 之后无法回滚；",
        "同步回调异常语义不同，afterCommit/afterCompletion 需谨慎。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-tx.png", FIG_DIR / "web" / "fig1-tx.jpg")

    svg_path2 = Path("/tmp/spring-sp7-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-tx-flow.png", FIG_DIR / "web" / "fig2-tx-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp7-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-tx-boundary.png", FIG_DIR / "web" / "fig3-tx-boundary.jpg")
