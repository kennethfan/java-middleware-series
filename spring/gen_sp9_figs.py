#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SP9 内容配图（手机版）：Spring MVC 请求处理。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-SpringMVC请求处理-figs"
SPRING = "#3b7a2a"


def fig1():
    b, y = header("图 1 · Spring MVC：调度 → 映射 → 适配 → 视图/异常/异步",
                  "Spring MVC 请求处理主链路",
                  ["Spring 6.2.19 · DispatcherServlet · RequestMappingHandlerAdapter",
                   "策略调度 → 映射匹配 → 参数/返回值 → 视图/异常/异步"])
    y = section(b, y, "① DispatcherServlet", SPRING)
    y = step(b, y, "初始化", "initStrategies：9 策略；doService 放 context/FlashMap", SPRING)
    y = step(b, y, "分发", "getHandler→getHandlerAdapter→preHandle→handle→postHandle", SPRING)
    y = step(b, y, "结果", "processDispatchResult：异常解析→render→afterCompletion", SPRING)
    y = step(b, y, "拦截器", "pre 正序/post·after 逆序；pre=false→afterCompletion", SPRING)
    y = step(b, y, "异常", "无 resolver 重抛；空 MAV→EXCEPTION_ATTRIBUTE", SPRING)
    y = step(b, y, "异步", "concurrentHandlingStarted→return；afterConcurrent…", SPRING, arrow_next=False)

    y = section(b, y, "② HandlerMapping", TEAL)
    y = step(b, y, "注册", "isHandler=@Controller；@RequestMapping/@HttpExchange", TEAL)
    y = step(b, y, "扫描", "MethodIntrospector→HandlerMethod→registerHandlerMethod", TEAL)
    y = step(b, y, "匹配", "RequestMappingInfo 全条件；直接路径优先→全量", TEAL)
    y = step(b, y, "排序", "pattern→params→headers→consumes→produces→methods", TEAL)
    y = step(b, y, "noMatch", "405/415/406/400；OPTIONS 自动 HttpOptionsHandler", TEAL)
    y = step(b, y, "属性", "URI/matrix vars/best pattern/producible media", TEAL, arrow_next=False)

    y = section(b, y, "③ HandlerAdapter 与参数", AMBER)
    y = step(b, y, "适配", "RMHA supports HandlerMethod；afterPropertiesSet 缓存 advice", AMBER)
    y = step(b, y, "参数", "getMethodArgumentValues：provided→resolver→校验", AMBER)
    y = step(b, y, "默认", "RequestParam/PathVariable/ModelAttribute/RequestBody…", AMBER)
    y = step(b, y, "兜底", "RequestParam(true)/ServletModelAttribute(true)", AMBER)
    y = step(b, y, "调用", "InvocableHandlerMethod.doInvoke：Kotlin/反射/ITE 解包", AMBER)
    y = step(b, y, "返回", "invokeAndHandle：@ResponseStatus→invoke→returnHandlers", AMBER, arrow_next=False)

    y = section(b, y, "④ 返回值、视图与配置", PURPLE)
    y = step(b, y, "消息", "@RequestBody/@ResponseBody→MessageConverter", PURPLE)
    y = step(b, y, "协商", "Content-Type/Accept+produces+converter；415/406", PURPLE)
    y = step(b, y, "实体", "ResponseEntity→HttpEntityProcessor；ProblemDetail", PURPLE)
    y = step(b, y, "视图", "MAV/View/String/void→ViewResolver→render", PURPLE)
    y = step(b, y, "转发/重定向", "InternalResourceView forward；RedirectView→FlashMap→302", PURPLE)
    y = step(b, y, "配置", "@EnableWebMvc；WebMvcConfigurer（Delegating）", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 异常处理", TEAL)
    y = step(b, y, "链", "ExceptionHandler→ResponseStatus→Default", TEAL)
    y = step(b, y, "局部", "@ExceptionHandler 本地→ControllerAdvice applicable", TEAL)
    y = step(b, y, "6.2", "cause 递归/produces+Accept/ExceptionDepthComparator", TEAL)
    y = step(b, y, "默认", "ErrorResponse/405/415/406/400/404/503/500", TEAL)
    y = step(b, y, "空 MAV", "handled→empty MAV→EXCEPTION_ATTRIBUTE", TEAL)
    y = step(b, y, "失败", "无 resolver→重抛；render 后 afterCompletion", TEAL, arrow_next=False)

    y = section(b, y, "⑥ 异步与边界", SPRING)
    y = step(b, y, "启动", "WebAsyncManager：Callable/DeferredResult/CompletionStage", SPRING)
    y = step(b, y, "状态", "NOT_STARTED→ASYNC_PROCESSING→RESULT_SET", SPRING)
    y = step(b, y, "重派发", "dispatch→hasConcurrentResult→wrapConcurrent", SPRING)
    y = step(b, y, "线程", "ThreadLocal 不传播；configureAsyncSupport 线程池", SPRING)
    y = step(b, y, "配置", "@EnableWebMvc/WebMvcConfigurer；Boot 无冲突", SPRING)
    y = step(b, y, "提醒", "@EnableWebMvc 关闭 Boot MVC 默认；SP10 自动配置", SPRING, arrow_next=False)

    y = section(b, y, "⑦ 易错与边界", SPRING)
    y = card(b, y, [
        "DispatcherServlet 策略调度；Mapping+Adapter 分工",
        "RequestMappingInfo 全条件+优先级；同分异常",
        "6.2 默认 PathPattern；尾斜杠不匹配；suffix 禁",
        "@ResponseBody 写 body；String 返回是视图名",
        "异步重派发；ThreadLocal 不传播；SimpleAsync",
        "SP10：Spring Boot 自动配置",
    ], color=SPRING)
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 一次 Spring MVC 请求的端到端处理流程",
                  "请求 → 映射 → 适配 → 响应",
                  ["输入：HTTP 请求；输出：响应/视图/异常映射",
                   "6.2.19 · 分支：无 handler/304/preHandle=false/异常/异步"])
    y = section(b, y, "① DispatcherServlet 入口", SPRING)
    y = step(b, y, "doService", "放 context/locale/theme/FlashMap；parse 路径", SPRING)
    y = step(b, y, "multipart", "checkMultipart：上传请求包装", SPRING)
    y = step(b, y, "getHandler", "遍历 handlerMappings 取首个 HandlerExecutionChain", SPRING)
    y = step(b, y, "noHandler", "无 handler→404 或 NoHandlerFoundException", SPRING, arrow_next=False)

    y = section(b, y, "② 适配与拦截", TEAL)
    y = step(b, y, "adapter", "supports(handler) 选 RequestMappingHandlerAdapter", TEAL)
    y = step(b, y, "304", "GET/HEAD checkNotModified 命中→直接返回", TEAL)
    y = step(b, y, "preHandle", "正序；false→afterCompletion(null) 并返回", TEAL)
    y = step(b, y, "handle", "解析参数→反射调用→返回值处理器", TEAL, arrow_next=False)

    y = section(b, y, "③ 返回与渲染", AMBER)
    y = step(b, y, "async?", "并发已启动→return（不 postHandle/afterCompletion）", AMBER)
    y = step(b, y, "postHandle", "逆序调用拦截器（视图渲染前）", AMBER)
    y = step(b, y, "processResult", "异常→resolver 链；有 MAV→render", AMBER)
    y = step(b, y, "render", "locale→viewResolvers→view.render；无 view→异常", AMBER)
    y = step(b, y, "afterComplete", "成功/异常后逆序 afterCompletion", AMBER, arrow_next=False)

    y = section(b, y, "④ 失败与分支", PURPLE)
    y = rows_card(b, y, [
        ("NoAdapter", "无 supports adapter→ServletException"),
        ("异常", "resolver 返回空 MAV→已写响应；全 null→重抛"),
        ("视图", "ModelAndViewDefiningException→直接取 MAV"),
        ("异步", "重派发再走拦截器；初始只 afterConcurrentHandlingStarted"),
    ], color=PURPLE)
    y = footer_box(b, y + 2, [
        "主链路：映射→适配→preHandle→handle→postHandle→render。",
        "空链/304/异常都会提前走对应的收尾出口。",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · WebAsyncManager 状态机与异步重派发边界",
                  "异步请求的状态机与重派发",
                  ["状态：未开始→异步处理中→结果已设置→重派发",
                   "6.2.19 · 失败：超时/错误/完成；ThreadLocal 不跨线程"])
    y = section(b, y, "① 状态与转移", SPRING)
    y = step(b, y, "NOT_STARTED", "startCallable/DeferredResult→startAsync 记录 mavContainer", SPRING)
    y = step(b, y, "ASYNC_PROCESSING", "任务线程执行；初始 doDispatch return 不 render", SPRING)
    y = step(b, y, "RESULT_SET", "CAS 成功写 concurrentResult；重复结果忽略", SPRING)
    y = step(b, y, "dispatch", "asyncComplete=false→asyncWebRequest.dispatch 重派发", SPRING)
    y = step(b, y, "re-dispatch", "doDispatch→getHandler→preHandle→ha.handle 继续", SPRING, arrow_next=False)

    y = section(b, y, "② 结果处理与失败", TEAL)
    y = step(b, y, "重派发", "hasConcurrentResult→取 context→clear→wrapConcurrentResult", TEAL)
    y = step(b, y, "Throwable", "ConcurrentResultHandlerMethod 直接抛→异常解析链", TEAL)
    y = step(b, y, "正常结果", "invokeAndHandle→postHandle/render", TEAL)
    y = step(b, y, "完成回调", "超时→AsyncRequestTimeoutException→503", TEAL, arrow_next=False)

    y = section(b, y, "③ 线程与上下文边界", AMBER)
    y = rows_card(b, y, [
        ("初始线程", "只 applyAfterConcurrentHandlingStarted；不 post/afterCompletion"),
        ("拦截器", "重派发再次 pre/post；afterCompletion 在重派发"),
        ("ThreadLocal", "Security/事务/Request/AopContext/MDC 不继承"),
        ("request scope", "异步线程访问 request Bean→异常"),
        ("taskExecutor", "默认 SimpleAsyncTaskExecutor（warn）；需配线程池"),
    ], color=AMBER)
    y = footer_box(b, y + 2, [
        "状态 CAS 保证结果只设置一次；超时/错误仍通过重派发进入异常解析。",
        "异步不是 wait，原请求线程立即释放；上下文要显式传递。",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    svg_path = Path("/tmp/spring-sp9-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-mvc.png", FIG_DIR / "web" / "fig1-mvc.jpg")

    svg_path2 = Path("/tmp/spring-sp9-mobile-fig2.svg")
    svg_path2.write_text(fig2(), encoding="utf-8")
    render(svg_path2, FIG_DIR / "fig2-mvc-flow.png", FIG_DIR / "web" / "fig2-mvc-flow.jpg")

    svg_path3 = Path("/tmp/spring-sp9-mobile-fig3.svg")
    svg_path3.write_text(fig3(), encoding="utf-8")
    render(svg_path3, FIG_DIR / "fig3-mvc-async.png", FIG_DIR / "web" / "fig3-mvc-async.jpg")
