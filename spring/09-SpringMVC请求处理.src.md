# Spring 源码深挖 ⑨/12 · Spring MVC 请求处理：DispatcherServlet、HandlerMapping、HandlerAdapter、视图解析、异常与异步

**Spring Framework 6.2.19 的 Spring MVC 是“DispatcherServlet 前端控制器 + 九大策略 + HandlerExecutionChain + HandlerAdapter”的分层调用。** ① **入口**：DispatcherServlet.onRefresh 调 initStrategies 初始化 multipartResolver、localeResolver、themeResolver、handlerMappings、handlerAdapters、handlerExceptionResolvers、requestToViewNameTranslator、viewResolvers、flashMapManager；doService 把 ApplicationContext、locale、theme、FlashMap 放入 request，按需 ServletRequestPathUtils.parseAndCache(request)（默认用 PathPatternParser 解析路径），再调 doDispatch。② **调度**：doDispatch：checkMultipart→getHandler 遍历 handlerMappings 取首个非 null 的 HandlerExecutionChain（含 handler 与匹配的拦截器）→无 handler 时 noHandlerFound（throwExceptionIfNoHandlerFound=true 抛 NoHandlerFoundException，默认 false 发 404）→getHandlerAdapter 找 supports 的 adapter（找不到抛 ServletException("No adapter for handler ...")）→GET/HEAD 时检查 LastModified/checkNotModified（可 304，未进 preHandle）→applyPreHandle→ha.handle(...)→若异步已启动直接 return→applyDefaultViewName→applyPostHandle（逆序）。③ **匹配**：RequestMappingHandlerMapping 由 @Controller 识别 handler、合并类级与方法级 @RequestMapping/@HttpExchange，RequestMappingInfo.getMatchingCondition 依次匹配 methods/params/headers/consumes/produces/paths/custom；lookupHandlerMethod 按 RequestMappingInfo.compareTo 排序并处理歧义、405/415/406/400。④ **参数与返回值**：RequestMappingHandlerAdapter 先 @ControllerAdvice/消息转换器/参数解析器/返回值处理器初始化；InvocableHandlerMethod 逐参数解析（注解、类型、兜底简单参数/模型属性）、校验并反射调用；ServletInvocableHandlerMethod.invokeAndHandle 处理 @ResponseStatus 与返回值处理器：@ResponseBody/ResponseEntity 走 HttpMessageConverter 并标记 requestHandled=true，String/void/ModelAndView 等走视图。⑤ **视图与 FlashMap**：render 用 LocaleResolver 与 viewResolvers 解析视图；InternalResourceView forward、RedirectView 重定向并通过 FlashMapManager 暂存属性供重定向后读取。⑥ **异常与异步**：HandlerExceptionResolver 链由 ExceptionHandlerExceptionResolver（本地 @ExceptionHandler→@ControllerAdvice，支持 cause 递归与 produces/Accept 媒体选择）、ResponseStatusExceptionResolver、DefaultHandlerExceptionResolver 组成；WebAsyncManager 用 NOT_STARTED→ASYNC_PROCESSING→RESULT_SET 状态机启动、设置结果并 dispatch() 重派发，异步线程不继承常规 ThreadLocal。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Spring 子系列 12 篇（核心 5 + 扩展 7），本文第 9 篇（扩展）：Spring MVC 请求处理。源码锁定 **Spring Framework 6.2.19**（tag v6.2.19，commit 6214eae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）。SP1 IoC 容器与 BeanDefinition；SP2 Bean 生命周期；SP3 @Autowired 依赖注入；SP4 循环依赖与三级缓存；SP5 AOP 代理；SP6 AOP 拦截器链；SP7 事务管理；SP8 事务传播；SP9 Spring MVC；SP10 Boot 自动配置；SP11 事件机制；SP12 常见坑与性能调优。
>
> **先纠正七个误区**：① DispatcherServlet 是策略化前端控制器，靠 HandlerMapping + HandlerAdapter，而不是直接反射；② RequestMappingInfo 全条件匹配与固定优先级排序，同分抛 Ambiguous；③ 6.2 默认 PathPatternParser、trailingSlashMatch=false、PathPattern 下不支持 suffix pattern；④ @ResponseBody/ResponseEntity 走 HttpMessageConverter 并标记 requestHandled，普通 String/void/ModelAndView 才走视图；⑤ 缺参数/缺参数名的语义取决于注解 required、参数名发现/兜底解析器；⑥ 异常解析顺序是本地 @ExceptionHandler→@ControllerAdvice，含 cause 递归、媒体类型/继承深度选择、ResponseStatus 与 Default 映射；⑦ 异步是 Servlet async + 重派发，不是当前线程等待，拦截器与线程上下文行为不同。

---

## 一、DispatcherServlet 主干：doDispatch、拦截器与结果渲染

![Spring MVC request handling](09-SpringMVC请求处理-figs/fig1-mvc.png)

DispatcherServlet 继承 FrameworkServlet（HttpServletBean→HttpServlet），启动时 onRefresh 调 initStrategies 初始化九大策略：initMultipartResolver、initLocaleResolver、initThemeResolver、initHandlerMappings、initHandlerAdapters、initHandlerExceptionResolvers、initRequestToViewNameTranslator、initViewResolvers、initFlashMapManager。默认按类型/约定 Bean 名查找（如 handlerMapping、handlerAdapter、viewResolver），找不到则对应策略为 null 或空列表；缺少 HandlerMapping/HandlerAdapter/ViewResolver 时请求会 404 或抛 ServletException。doService 会把 WebApplicationContext、locale、theme、FlashMap 放入 request，并把路径解析结果缓存到 ServletRequestPathUtils，让后续拦截器、映射、控制器都能复用同一解析路径；默认解析器是 PathPatternParser，与旧的 AntPathMatcher 在尾斜杠、通配符、suffix pattern 上行为不同。

doDispatch 是请求生命周期的主干。它先 checkMultipart（上传请求包装成 MultipartHttpServletRequest），然后 getHandler 逐个 handlerMappings 调 getHandler(request)，取第一个非 null 的 HandlerExecutionChain；没有则 noHandlerFound（throwExceptionIfNoHandlerFound 默认 false，直接 `response.sendError(404)`，设为 true 才抛 NoHandlerFoundException 进入异常解析链）。接着 getHandlerAdapter(handler) 找到 supports 的 adapter，找不到抛 ServletException("No adapter for handler ...")。GET/HEAD 请求还会计算 lastModified 并 checkNotModified，命中 304 时直接返回，**不会执行 preHandle**。然后 applyPreHandle 正序调用拦截器，任一返回 false 就 triggerAfterCompletion(null) 并结束（此时已成功 preHandle 的拦截器会逆序收尾）。ha.handle(...) 真正调用 handler；RequestMappingHandlerAdapter 返回 ModelAndView，@ResponseBody 类 handler 可能在内部直接写响应并令 mavContainer 标记 handled。若 WebAsyncUtils.getAsyncManager(request).isConcurrentHandlingStarted() 为 true，则直接 return（finally 调 applyAfterConcurrentHandlingStarted，不调 postHandle/afterCompletion）。正常返回后 applyDefaultViewName、applyPostHandle（拦截器逆序）；异常存入 dispatchException，Throwable(Error) 被包成 ServletException("Handler dispatch failed: ...") 同样交给 processDispatchResult。

```java
try {
    processedRequest = checkMultipart(request);
    multipartRequestParsed = (processedRequest != request);

    // Determine handler for the current request.
    mappedHandler = getHandler(processedRequest);
    if (mappedHandler == null) {
        noHandlerFound(processedRequest, response);
        return;
    }

    // Determine handler adapter for the current request.
    HandlerAdapter ha = getHandlerAdapter(mappedHandler.getHandler());

    // Process last-modified header, if supported by the handler.
    String method = request.getMethod();
    boolean isGet = HttpMethod.GET.matches(method);
    if (isGet || HttpMethod.HEAD.matches(method)) {
        long lastModified = ha.getLastModified(request, mappedHandler.getHandler());
        if (new ServletWebRequest(request, response).checkNotModified(lastModified) && isGet) {
            return;
        }
    }

    if (!mappedHandler.applyPreHandle(processedRequest, response)) {
        return;
    }

    // Actually invoke the handler.
    mv = ha.handle(processedRequest, response, mappedHandler.getHandler());

    if (asyncManager.isConcurrentHandlingStarted()) {
        return;
    }

    applyDefaultViewName(processedRequest, mv);
    mappedHandler.applyPostHandle(processedRequest, response, mv);
}
catch (Exception ex) {
    dispatchException = ex;
}
catch (Throwable err) {
    // As of 4.3, we're processing Errors thrown from handler methods as well,
    // making them available for @ExceptionHandler methods and other scenarios.
    dispatchException = new ServletException("Handler dispatch failed: " + err, err);
}
processDispatchResult(processedRequest, response, mappedHandler, mv, dispatchException);
```

processDispatchResult 把异常解析、视图渲染、afterCompletion 串起来。异常若为 ModelAndViewDefiningException（例如 @ModelAttribute 方法或拦截器要求直接跳转登录）直接取其 MAV；其它走 processHandlerException 链。processHandlerException 先移除 PRODUCIBLE_MEDIA_TYPES_ATTRIBUTE，在响应未 committed 时删除 Content-Type/Content-Disposition 并 resetBuffer()（保留其它头），再按序调 handlerExceptionResolvers，第一个返回非 null MAV 的 resolver 胜出；若返回的 exMv.isEmpty()，只把异常挂到 request 的 EXCEPTION_ATTRIBUTE 并返回 null（表示 resolver 已在 response 上 sendError 或写响应，不再渲染视图）；非空 error MAV 会先补默认 view name、WebUtils.exposeErrorRequestAttributes（jakarta.servlet.error.&#42;）。mv != null &amp;&amp; !mv.wasCleared() 时 render：LocaleResolver 设 locale、viewResolvers 按顺序解析 view name 或直接用 MAV 的 View，都没有时抛 ServletException("Could not resolve view with name ...")，最后 view.render(toRender, request, response)；若 MAV 有 status，则设 View.RESPONSE_STATUS_ATTRIBUTE 和 response status。最后（非异步）mappedHandler.triggerAfterCompletion(request, response, null)。如果 processDispatchResult 自己抛异常，则外层 catch 会以该异常再次调用 triggerAfterCompletion(ex)——这就是 afterCompletion 的 ex 有时是原异常、有时是 null 的原因。

HandlerExecutionChain 是拦截器执行的载体：applyPreHandle 正序，某拦截器 preHandle 返回 false 会立刻 triggerAfterCompletion(null) 并返回 false；interceptorIndex 记录最后一个成功的下标，triggerAfterCompletion 只回调下标 &lt;= interceptorIndex 的拦截器且逆序；applyPostHandle 纯逆序（即使 postHandle 抛异常也不会自动调用 afterCompletion；异常由 DispatcherServlet 捕获，最终仍会走 triggerAfterCompletion）；afterCompletion 抛异常只记日志；异步下初始线程只调用 applyAfterConcurrentHandlingStarted（只通知 AsyncHandlerInterceptor，异常也只记日志），afterCompletion 等异步重派发完成后再调。AbstractHandlerMapping.getHandler 会在 handler 解析后加拦截器：adaptedInterceptors 中非 MappedInterceptor 的拦截器全部加入，MappedInterceptor 仅在 matches(request) 为 true 时加入；然后处理 CORS 预检（CorsInterceptor/预检 handler）。


下图把一次请求从进 DispatcherServlet 到写出响应的主链路画成端到端流程：输入是 HTTP 请求；输出是渲染后的响应或异常映射结果；图中把“无 handler 404”“无 adapter 异常”“304 短路”“preHandle=false”“异常 resolver 链”“异步重派发”作为分支标出。

![图 2 · 一次 Spring MVC 请求的端到端处理流程](09-SpringMVC请求处理-figs/fig2-mvc-flow.png)

## 二、HandlerMapping 注册：@Controller、HandlerMethod 与 @RequestMapping 合并

AbstractHandlerMapping.getHandler：getHandlerInternal(request) 返回 handler（可为 HandlerMethod/对象/beanName；RequestMappingHandlerMapping 返回 `HandlerMethod.createWithResolvedBean()`）；无匹配用 defaultHandler；String 当 beanName 从容器解析；getHandlerExecutionChain 把 adaptedInterceptors 中所有非 MappedInterceptor 的拦截器加进链，MappedInterceptor 仅在 matches(request) 为 true 时加入；然后 CORS 配置合并到预检处理链。initApplicationContext 在容器初始化时检测 MappedInterceptor bean、检测 PathMatchConfigurer 等；initLookupPath 默认用 ServletRequestPathUtils 解析请求路径（PathPattern 场景），UrlPathHelper 用于 AntPathMatcher/兼容模式。HandlerMapping 的选用按 order 排序：RequestMappingHandlerMapping 通常 order=0，BeanNameUrlHandlerMapping/SimpleUrlHandlerMapping/ResourceHandlerMapping 等按配置；DispatcherServlet 遍历顺序遇到的第一个非 null handler 就是最终 handler，后面的 mapping 不会再被询问，因此自定义 mapping 的 order 与“是否返回 null”会直接影响路由结果。

RequestMappingHandlerMapping.afterPropertiesSet 创建 RequestMappingInfo.BuilderConfiguration，默认用 PathPatternParser（默认 parser 且配置了 suffix pattern 时会退回 Ant 兼容；否则要求 useSuffixPatternMatch/useRegisteredSuffixPatternMatch 均为 false），默认 useTrailingSlashMatch=false；可配 PathMatchConfigurer 的 pattern parser/path matcher/path prefix/trailing slash。getMappingForMethod 先取方法级注解（@RequestMapping 或 6.1+ 的 @HttpExchange，两者同时存在会 Assert.state 失败），有则再取类级并 typeInfo.combine(info)（类级前缀与条件合并到方法级），isEmptyMapping() 时把路径改为 ""/"/"，应用 getPathPrefix(handlerType)（configurePathMatch().addPathPrefix）后返回。isHandler 只要求类上有 @Controller（@RestController 元注解包含它）；AbstractHandlerMethodMapping.initHandlerMethods 遍历单例 bean 名，processCandidateBean 先 getType（不提前实例化）再 detectHandlerMethods：MethodIntrospector.selectMethods(userType, ...) 找带映射的方法，AopUtils.selectInvocableMethod 处理代理/接口，然后 registerHandlerMethod 注册进 MappingRegistry（含直接路径索引）。


lookupHandlerMethod(lookupPath, request)：先用 getMappingsByDirectPath(lookupPath) 直接路径索引查候选并 addMatchingMappings，为空才遍历全部注册；getMatchingMapping 就是 RequestMappingInfo.getMatchingCondition(request)。多个匹配时用 RequestMappingInfo.compareTo 排序，取第一个；若 matches.size()&gt;1 且前两名 compareTo==0：CORS 预检场景有多个带 CORS 配置的候选会返回 PREFLIGHT_AMBIGUOUS_MATCH（让 CORS 处理拒绝），否则抛 IllegalStateException("Ambiguous handler methods mapped for '...': {...}")。选中后把 BEST_MATCHING_HANDLER_ATTRIBUTE 设为 HandlerMethod，调 handleMatch 写入路径匹配细节；无匹配调用 handleNoMatch，对“URL 匹配但方法/参数/头/媒体类型不匹配”的候选抛出具体异常。

```java
protected HandlerMethod lookupHandlerMethod(String lookupPath, HttpServletRequest request) throws Exception {
    List<Match> matches = new ArrayList<>();
    List<T> directPathMatches = this.mappingRegistry.getMappingsByDirectPath(lookupPath);
    if (directPathMatches != null) {
        addMatchingMappings(directPathMatches, matches, request);
    }
    if (matches.isEmpty()) {
        addMatchingMappings(this.mappingRegistry.getRegistrations().keySet(), matches, request);
    }
    if (!matches.isEmpty()) {
        Match bestMatch = matches.get(0);
        if (matches.size() > 1) {
            Comparator<Match> comparator = new MatchComparator(getMappingComparator(request));
            matches.sort(comparator);
            bestMatch = matches.get(0);
            if (CorsUtils.isPreFlightRequest(request)) {
                for (Match match : matches) {
                    if (match.hasCorsConfig()) {
                        return PREFLIGHT_AMBIGUOUS_MATCH;
                    }
                }
            }
            else {
                Match secondBestMatch = matches.get(1);
                if (comparator.compare(bestMatch, secondBestMatch) == 0) {
                    Method m1 = bestMatch.getHandlerMethod().getMethod();
                    Method m2 = secondBestMatch.getHandlerMethod().getMethod();
                    String uri = request.getRequestURI();
                    throw new IllegalStateException(
                            "Ambiguous handler methods mapped for '" + uri + "': {" + m1 + ", " + m2 + "}");
                }
            }
        }
        request.setAttribute(BEST_MATCHING_HANDLER_ATTRIBUTE, bestMatch.getHandlerMethod());
        handleMatch(bestMatch.mapping, lookupPath, request);
        return bestMatch.getHandlerMethod();
    }
    else {
        return handleNoMatch(this.mappingRegistry.getRegistrations().keySet(), lookupPath, request);
    }
}
```

RequestMappingInfo 的条件包括 PathPatternsRequestCondition/PatternsRequestCondition（二选一，取决于 parser）、RequestMethodsRequestCondition、ParamsRequestCondition、HeadersRequestCondition、ConsumesRequestCondition、ProducesRequestCondition、RequestConditionHolder（custom）；getMatchingCondition 依次检查 methods→params→headers→consumes→produces→paths→custom，返回裁剪后的 info 或 null；compareTo 的优先级：HEAD 请求先比 methods，再比 path 模式（更具体、字面量优先于变量、更长模式优先等由 PathPattern/Ant 条件的 comparator 决定），然后 params、headers、consumes、produces、methods（显式声明优先于未声明）、custom。handleNoMatch 的映射：方法不匹配且请求是 OPTIONS 时返回内置 HttpOptionsHandler 的 HandlerMethod，否则抛 HttpRequestMethodNotSupportedException（405，带 Allow 头）；consumes 不匹配抛 HttpMediaTypeNotSupportedException（415）；produces 不匹配抛 HttpMediaTypeNotAcceptableException（406）；params 不匹配抛 UnsatisfiedServletRequestParameterException（400）。handleMatch 会把 BEST_MATCHING_PATTERN_ATTRIBUTE、URI_TEMPLATE_VARIABLES_ATTRIBUTE、MATRIX_VARIABLES_ATTRIBUTE、PRODUCIBLE_MEDIA_TYPES_ATTRIBUTE 写入 request，并通知 Observation context 当前 path pattern（6.2 可观测性）。

## 三、HandlerAdapter 与参数解析：RequestMappingHandlerAdapter

DispatcherServlet 通过 `HandlerAdapter.supports(handler)` 选适配器：RequestMappingHandlerAdapter 的 supportsInternal 恒 true（处理所有 HandlerMethod），所以 HandlerMethod 都交给它；AbstractHandlerMethodAdapter.supports 先检查 HandlerMethod 再 supportsInternal；SimpleControllerHandlerAdapter 处理传统 Controller，HttpRequestHandlerAdapter 处理 HttpRequestHandler（含资源 handler）。HandlerAdapter 还有 getLastModified（默认 -1）供 DispatcherServlet 做 304 检查。RequestMappingHandlerAdapter.afterPropertiesSet 先扫描 @ControllerAdvice 缓存到 modelAttributeAdviceCache/initBinderAdviceCache/requestResponseBodyAdvice（RequestBodyAdvice/ResponseBodyAdvice 排序），初始化消息转换器（若未设置则至少 ByteArray/String/AllEncompassingForm，Jackson 等由 WebMvcConfigurationSupport/Boot 追加），再初始化参数解析器 Composite、返回值处理器 Composite、@InitBinder 解析器与 MethodValidator（有 Bean Validation 时）。默认参数解析器顺序如上：注解类（@RequestParam、@RequestParam Map、@PathVariable、@PathVariable Map、@MatrixVariable、@ModelAttribute、@RequestBody、@RequestPart、@RequestHeader、@CookieValue、@Value、@SessionAttribute、@RequestAttribute）→类型类（ServletRequest/Response、HttpEntity、RedirectAttributes、Model、Map、Errors、SessionStatus、UriComponentsBuilder、Kotlin Continuation）→自定义→兜底（PrincipalMethodArgumentResolver、@RequestParam 简单类型按参数名、@ModelAttribute 复杂对象模型绑定）。


InvocableHandlerMethod.getMethodArgumentValues 逐参数：初始化参数名发现（ParameterNameDiscoverer，依赖 -parameters/调试信息/显式 name）；先查 providedArgs（异常处理器里的异常/cause/HandlerMethod、HandlerMethod 参数等），命中直接用；否则 HandlerMethodArgumentResolverComposite 找 supportsParameter 的 resolver，找不到抛 IllegalStateException("No suitable resolver for argument ...")；解析异常只记 debug 后原样抛出给异常解析链（HttpMessageNotReadableException/MethodArgumentNotValidException 等由后续 resolver 变成 HTTP 状态）。解析后若有 Bean Validation，methodValidator.applyArgumentValidation 校验方法参数；doInvoke 处理 Kotlin suspend/Flow（KotlinDelegate）并反射 method.invoke(getBean(), args)，InvocationTargetException 解包出 RuntimeException/Error/Exception 原样抛（交给异常解析器），IllegalArgumentException 转 IllegalStateException("Could not invoke ...")。

```java
protected Object[] getMethodArgumentValues(NativeWebRequest request, @Nullable ModelAndViewContainer mavContainer,
        Object... providedArgs) throws Exception {

    MethodParameter[] parameters = getMethodParameters();
    if (ObjectUtils.isEmpty(parameters)) {
        return EMPTY_ARGS;
    }

    Object[] args = new Object[parameters.length];
    for (int i = 0; i < parameters.length; i++) {
        MethodParameter parameter = parameters[i];
        parameter.initParameterNameDiscovery(this.parameterNameDiscoverer);
        args[i] = findProvidedArgument(parameter, providedArgs);
        if (args[i] != null) {
            continue;
        }
        if (!this.resolvers.supportsParameter(parameter)) {
            throw new IllegalStateException(formatArgumentError(parameter, "No suitable resolver"));
        }
        try {
            args[i] = this.resolvers.resolveArgument(parameter, mavContainer, request, this.dataBinderFactory);
        }
        catch (Exception ex) {
            // Leave stack trace for later, exception may actually be resolved and handled...
            if (logger.isDebugEnabled()) {
                String exMsg = ex.getMessage();
                if (exMsg != null && !exMsg.contains(parameter.getExecutable().toGenericString())) {
                    logger.debug(formatArgumentError(parameter, exMsg));
                }
            }
            throw ex;
        }
    }
    return args;
}
```

ServletInvocableHandlerMethod.invokeAndHandle 负责调用后处理返回值和 @ResponseStatus：先 invokeForRequest（内部解析参数+反射调用），再 setResponseStatus（@ResponseStatus 有 reason 用 sendError(status, reason)，否则 setStatus 并写 View.RESPONSE_STATUS_ATTRIBUTE 供 RedirectView 使用）。若返回值为 null 且“请求未修改/ResponseStatus 已设/ResponseStatus reason 已有/mavContainer 已 handled”，则标 requestHandled=true 直接返回；否则调 returnValueHandlers.handleReturnValue(returnValue, returnValueType, mavContainer, webRequest)。若返回值非 null 但 @ResponseStatus(reason) 已有，同样标 handled 并返回。最终 getModelAndView 看到 handled 就不返回 MAV，DispatcherServlet 不再渲染视图。

```java
public void invokeAndHandle(ServletWebRequest webRequest, ModelAndViewContainer mavContainer,
        Object... providedArgs) throws Exception {

    Object returnValue = invokeForRequest(webRequest, mavContainer, providedArgs);
    setResponseStatus(webRequest);

    if (returnValue == null) {
        if (isRequestNotModified(webRequest) || getResponseStatus() != null || mavContainer.isRequestHandled()) {
            disableContentCachingIfNecessary(webRequest);
            mavContainer.setRequestHandled(true);
            return;
        }
    }
    else if (StringUtils.hasText(getResponseStatusReason())) {
        mavContainer.setRequestHandled(true);
        return;
    }

    mavContainer.setRequestHandled(false);
    Assert.state(this.returnValueHandlers != null, "No return value handlers");
    try {
        this.returnValueHandlers.handleReturnValue(
                returnValue, getReturnValueType(returnValue), mavContainer, webRequest);
    }
    catch (Exception ex) {
        if (logger.isTraceEnabled()) {
            logger.trace(formatErrorForReturnValue(returnValue), ex);
        }
        throw ex;
    }
}
```

invokeHandlerMethod 的完整装配还会建立 WebAsyncManager 的 AsyncWebRequest、taskExecutor、callable/deferred 拦截器；ModelFactory 处理 @SessionAttributes/@ModelAttribute 方法与参数；ModelAndViewContainer 先放入 input FlashMap 的属性。若 WebAsyncManager.hasConcurrentResult()（异步重派发），它从 concurrentResultContext 取 ModelAndViewContainer、清除 concurrentResult，并用 invocableMethod.wrapConcurrentResult(result) 包装（ConcurrentResultHandlerMethod 不真正反射调用 handler，而是按 result 类型返回结果/抛异常），然后 invokeAndHandle；若异步已启动则返回 null，不生成 MAV。getModelAndView 在 modelFactory.updateModel 后：requestHandled 返回 null；否则用 mavContainer.getViewName()/getView()/model/status 构造 ModelAndView；若 model 是 RedirectAttributes，把 flashAttributes 放进 RequestContextUtils.getOutputFlashMap(request)。参数绑定失败（缺 @RequestParam、类型转换、校验）会以对应异常进入异常解析链：MissingServletRequestParameterException 400、MethodArgumentNotValidException/HandlerMethodValidationException 400、HttpMessageNotReadableException 400、TypeMismatchException 400。

## 四、返回值处理与消息转换：@ResponseBody、ResponseEntity 与内容协商

默认返回值处理器顺序：ModelAndViewMethodReturnValueHandler（ModelAndView/6.2 FragmentsRendering）→ModelMethodProcessor（Model）→ViewMethodReturnValueHandler（View）→ResponseBodyEmitterReturnValueHandler（ResponseBodyEmitter/SseEmitter）→StreamingResponseBodyReturnValueHandler→ResponseEntityReturnValueHandler（6.2 委托 HttpEntityMethodProcessor 处理 ResponseEntity/ResponseBodyEmitter）→HttpHeadersReturnValueHandler→CallableMethodReturnValueHandler→DeferredResultMethodReturnValueHandler（DeferredResult/ListenableFuture/CompletionStage）→AsyncTaskMethodReturnValueHandler（WebAsyncTask）→ServletModelAttributeMethodProcessor(false)（@ModelAttribute 返回）→RequestResponseBodyMethodProcessor（@ResponseBody）→ViewNameMethodReturnValueHandler（String/void）→MapMethodProcessor→custom→ModelAndViewResolverMethodReturnValueHandler 或兜底 ServletModelAttributeMethodProcessor(true)。这个顺序解释了：@RestController 返回 String 写 JSON/文本正文而不是 view name；返回 ModelAndView 即使类上有 @ResponseBody 也先被 ModelAndViewMethodReturnValueHandler 处理、仍走视图；返回 Map 在 @ResponseBody 之外会被当作 model 渲染，在 @RestController 下则命中 @ResponseBody 处理器写 JSON。


RequestResponseBodyMethodProcessor 同时是参数解析器和返回值处理器：supportsParameter 仅 @RequestBody；supportsReturnType 检查方法/所在类是否有 @ResponseBody（含 @RestController 元注解）。resolveArgument 把参数 nestedIfOptional() 后 readWithMessageConverters（按 Content-Type 与 canRead 选 HttpMessageConverter，无匹配抛 HttpMediaTypeNotSupportedException，内容不可读/缺必填体抛 HttpMessageNotReadableException），再用 binderFactory 创建 WebDataBinder、validateIfApplicable（@Valid/@Validated）并在有错误且需要绑定结果时抛 MethodArgumentNotValidException（否则把 BindingResult 放入 Model 供后续参数）。handleReturnValue 设 `mavContainer.setRequestHandled(true)`；若返回 ProblemDetail，写 status/instance（6.2 RFC 9457）并触达 ErrorResponse.Interceptor；然后 writeWithMessageConverters：响应已有具体 Content-Type 则用它，否则用 ContentNegotiationManager 解析 Accept 与 produces 属性/转换器可写类型取兼容媒体类型，按 specificity 排序；遍历 HttpMessageConverter，应用 ResponseBodyAdvice.beforeBodyWrite，写响应；无兼容类型抛 HttpMediaTypeNotAcceptableException，无转换器抛 HttpMessageNotWritableException。

@ResponseBody 的读写都用 HttpMessageConverter 列表：默认最小集合是 ByteArray/String/AllEncompassingForm；WebMvcConfigurationSupport/Boot 会加入 Jackson（MappingJackson2HttpMessageConverter）、Gson/Jsonb/XML/Protobuf 等（看 classpath），并可通过 configureMessageConverters/extendMessageConverters 定制。RequestResponseBodyAdviceChain 在读写前后回调 RequestBodyAdvice/ResponseBodyAdvice（@ControllerAdvice 可实现）。ResponseEntity/RequestEntity/HttpEntity 由 HttpEntityMethodProcessor 处理（泛型 HttpEntity&lt;T&gt; body 用消息转换器、支持无 body 的 headers/status）。void 返回值且 response 已写/已设状态时，因为 returnValue==null 且 mavContainer handled 等条件走 handled；@ResponseStatus 对 @ExceptionHandler/异常类同样由 ServletInvocableHandlerMethod.setResponseStatus 或 ResponseStatusExceptionResolver 处理。

内容协商的边界要记清：请求侧 @RequestBody 由 Content-Type 选择 canRead 的转换器；响应侧 @ResponseBody 由 Accept 与 produces（及转换器 canWrite）选择，ResponseEntity 显式设置的 Content-Type 优先；@RestController 返回 ProblemDetail/ResponseEntity&lt;ProblemDetail&gt; 会写 RFC 9457 结构；如果响应已经是 committed（例如手写 response.getWriter().write 后又返回对象），再走转换器会抛 HttpMessageNotWritableException；@ResponseBody 与消息转换失败都会进入异常解析或默认错误响应，而不是回退成视图。ModelAndView/String/void/Map 等路径与 @ResponseBody 是互斥的 return value handler 选择，不是“两者都执行”。

## 五、视图解析、重定向、FlashMap 与 WebMvc 配置

非 @ResponseBody 的 handler 返回值由 ModelAndViewMethodReturnValueHandler/ViewNameMethodReturnValueHandler/MapMethodProcessor/ServletModelAttributeMethodProcessor 等填充 mavContainer（viewName/view/model/status）；getModelAndView 在 modelFactory.updateModel 后构造 ModelAndView(viewName, model, status)，RedirectAttributes 的 flash attrs 放入 RequestContextUtils.getOutputFlashMap(request)。DispatcherServlet.render 先设 locale，再按 viewResolvers 顺序 resolveViewName；若 MAV 无 viewName 但带具体 View 则直接用；若都没有抛 ServletException。InternalResourceView（forward:/默认 JSP/Thymeleaf 等）renderMergedOutputModel 把 model 暴露为 request 属性、exposeHelpers、prepareForRendering 处理 forward: 前缀、取 RequestDispatcher，若响应已提交/正在 include 则 include，否则 forward（forward 后仍会返回 DispatcherServlet，后续流程需符合 Servlet 响应提交规则）。redirect: 前缀由 UrlBasedViewResolver 创建 RedirectView。


RedirectView.renderMergedOutputModel：createTargetUrl（支持 URI template 变量替换、contextRelative、propagateQueryParams/exposeModelAttributes 拼 model 参数、从当前 request 取 URI 变量）、updateTargetUrl（应用自定义变量）、RequestContextUtils.saveOutputFlashMap(targetUrl, request, response)（把 output FlashMap 按目标路径/参数匹配存入 FlashMapManager，默认 SessionFlashMapManager 存 session，也支持 cookie/request 实现）、sendRedirect（http10Compatible 决定 302/303，encodeRedirectURL）。下一次请求 doService 里 flashMapManager.retrieveAndUpdate(request, response) 把匹配的输入 FlashMap 放 INPUT_FLASH_MAP_ATTRIBUTE（只读）并创建新的 OUTPUT_FLASH_MAP_ATTRIBUTE 供本次请求写；控制器可用 RedirectAttributes.addFlashAttribute 或 ModelAndView/session 属性传递重定向后的数据；addAttribute 是 query 参数，addFlashAttribute 是服务端暂存、重定向后一次读取；`RequestContextUtils.getInputFlashMap/getOutputFlashMap` 用于读取。RedirectView 不依赖 JSP，重定向响应提交后结束；ContentNegotiatingViewResolver 可按媒体类型选择 view（JSON/XML View 等）；RequestToViewNameTranslator 可把无返回值请求路径（/users/list）翻译成 view name；@ResponseBody 路径不创建 View；ModelAndView.clear()/wasCleared() 标记已处理。


配置入口：@EnableWebMvc 导入 DelegatingWebMvcConfiguration（继承 WebMvcConfigurationSupport，@Autowired(required=false) setConfigurers(List&lt;WebMvcConfigurer&gt;) 把多个 WebMvcConfigurer 委托给 WebMvcConfigurerComposite）；WebMvcConfigurationSupport 注册 RequestMappingHandlerMapping（order 0）、RequestMappingHandlerAdapter、ExceptionHandlerExceptionResolver、ResponseStatusExceptionResolver、DefaultHandlerExceptionResolver、mvcViewResolver、beanNameUrlHandlerMapping、resourceHandlerMapping、mvcConversionService/mvcValidator/mvcContentNegotiationManager 等；WebMvcConfigurer 提供 addInterceptors、configurePathMatch、addResourceHandlers、configureMessageConverters/extendMessageConverters、addArgumentResolvers/addReturnValueHandlers、configureHandlerExceptionResolvers/extendHandlerExceptionResolvers、configureAsyncSupport、addCorsMappings、addViewControllers、configureViewResolvers、addFormatters、6.2 的 addErrorResponseInterceptors、getValidator/getMessageCodesResolver。Spring Boot 的 WebMvcAutoConfiguration 在不存在 WebMvcConfigurationSupport Bean 时自动配置 MVC；一旦使用 @EnableWebMvc 就关闭 Boot 的 MVC 默认（Jackson/静态资源/默认 converter/日期格式等需自己补全），所以 Boot 项目推荐实现 WebMvcConfigurer 定制而不是加 @EnableWebMvc。@Controller/@RestController 由组件扫描注册，@ControllerAdvice 由 ExceptionHandlerExceptionResolver/RequestMappingHandlerAdapter 扫描并与 RequestResponseBodyAdviceChain 生效。

## 六、异常处理：HandlerExceptionResolver 链与 @ExceptionHandler

DispatcherServlet.processHandlerException 先清 PRODUCIBLE_MEDIA_TYPES_ATTRIBUTE、未 committed 时删 Content-Type/Content-Disposition 并 resetBuffer()（保留其它头），再按序调 handlerExceptionResolvers（WebMvcConfigurationSupport 注册 ExceptionHandlerExceptionResolver、ResponseStatusExceptionResolver、DefaultHandlerExceptionResolver；Boot 同样有 HandlerExceptionResolverComposite，其 order 默认 LOWEST_PRECEDENCE）；第一个返回非 null MAV 的 resolver 胜出；ModelAndViewDefiningException 不经过 resolver 直接用其 MAV；resolver 返回 new ModelAndView()（empty）会令 processHandlerException 返回 null 并把异常挂 request 属性，通常表示响应已由 resolver 完成（@ResponseBody 异常处理/sendError）；所有 resolver 返回 null 时重抛原异常（容器 500 或 Boot /error）。

ExceptionHandlerExceptionResolver 初始化时扫描 @ControllerAdvice 建 ExceptionHandlerMethodResolver 缓存（只收有 @ExceptionHandler 的 advice）；doResolveHandlerMethodException 先找 handler method（本地 controller 的 @ExceptionHandler 优先，再 @ControllerAdvice 按 isApplicableToBeanType：basePackages/assignableTypes/annotations），构建 ServletInvocableHandlerMethod 用独立参数解析器/返回值处理器（默认支持 SessionAttribute/RequestAttribute/ServletRequest/ServletResponse/RedirectAttributes/Model/Principal 等 + 异常/cause 参数 + provided HandlerMethod），invokeAndHandle(webRequest, mavContainer, exceptions..., handlerMethod)；@ExceptionHandler 若自身抛其他异常且不在异常原因链中只记 warn 并返回 null（交给下一个 resolver），客户端断开（AsyncRequestNotUsableException 等）返回空 MAV；返回 handled（如 @ResponseBody/ResponseEntity）则 new ModelAndView()；否则用 mavContainer 构造 MAV（含 model/status/view；RedirectAttributes 的 flash 写入 output map）。ExceptionHandlerMethodResolver.resolveExceptionMapping(Throwable, MediaType) 会先按异常类找映射，找不到递归沿 getCause() 找原因；resolveExceptionMappingByExceptionType 按异常类型 isAssignableFrom 与 produces/Accept 媒体兼容筛选，多个用 ExceptionDepthComparator（最近异常类优先）加媒体类型更具体优先，并缓存 ExceptionMapping(exceptionType, mediaType)；@ExceptionHandler(produces=...) 6.2 支持按媒体类型选择不同 handler，并设置 PRODUCIBLE_MEDIA_TYPES_ATTRIBUTE。

```java
public ExceptionHandlerMappingInfo resolveExceptionMapping(Throwable exception, MediaType mediaType) {
    ExceptionHandlerMappingInfo mappingInfo = resolveExceptionMappingByExceptionType(exception.getClass(), mediaType);
    if (mappingInfo == null) {
        Throwable cause = exception.getCause();
        if (cause != null) {
            mappingInfo = resolveExceptionMapping(cause, mediaType);
        }
    }
    return mappingInfo;
}

@Nullable
public Method resolveMethodByExceptionType(Class<? extends Throwable> exceptionType) {
    ExceptionHandlerMappingInfo mappingInfo = resolveExceptionMappingByExceptionType(exceptionType, MediaType.ALL);
    return (mappingInfo != null) ? mappingInfo.getHandlerMethod() : null;
}
```

ResponseStatusExceptionResolver 处理异常类上的 @ResponseStatus（ResponseStatus 元注解/异常子类）以及 ResponseStatusException；通过 response.sendError(status, reason)（无 reason 则 sendError(status)），返回 new ModelAndView()（empty）。DefaultHandlerExceptionResolver：6.2 先判断 ErrorResponse 接口异常，调用专门的 handle... 方法或 handleErrorResponse(errorResponse, ...)（设置 status/headers/ProblemDetail 6.2），覆盖 HttpRequestMethodNotSupportedException（405+Allow）、HttpMediaTypeNotSupportedException（415+Accept）、HttpMediaTypeNotAcceptableException（406）、MissingPathVariableException（500）、MissingServletRequestParameterException（400）、MissingServletRequestPartException（400）、ServletRequestBindingException（400）、MethodArgumentNotValidException（400）、HandlerMethodValidationException（400，6.2）、NoHandlerFoundException（404）、NoResourceFoundException（404，6.2 静态资源）、AsyncRequestTimeoutException（503）；之后再处理 ConversionNotSupportedException（500）、TypeMismatchException（400）、HttpMessageNotReadableException（400）、HttpMessageNotWritableException（500）、MethodValidationException（400）等。NoHandlerFoundException 只在 DispatcherServlet.throwExceptionIfNoHandlerFound=true 时产生（默认 false 直接 sendError 404）；NoResourceFoundException 由资源 handler 抛出，Boot 3 默认会走它产生 404（若开启 throw）；ResponseStatusException/@ResponseStatus 的 reason 会走 sendError 或 ProblemDetail；DefaultHandlerExceptionResolver 返回空 MAV 表示已写状态；没有匹配异常时异常继续抛，最后由容器错误页/Boot /error 处理；@ExceptionHandler 的 @ResponseStatus 可与 @ResponseBody 组合；EXCEPTION_ATTRIBUTE 可在 JSP/错误视图中用 ${exception} 取原异常；HandlerInterceptor.afterCompletion 在异常处理后仍以 null 调用（除非 render/resolver 失败抛出的异常走外层 catch）。

异常解析顺序最容易误判：ExceptionHandlerExceptionResolver、ResponseStatusExceptionResolver、DefaultHandlerExceptionResolver 是按列表顺序依次尝试的，不是“按异常类型最匹配的全局唯一 resolver”。本地 controller 的 @ExceptionHandler 优先于全局 @ControllerAdvice；@ControllerAdvice 的适用范围（basePackages/assignableTypes/annotations）决定它是否参与；@ExceptionHandler 声明在异常父类/handler 的异常类上时按异常继承距离选择；6.2 对包装异常会继续沿 cause 链找映射，所以 `@ExceptionHandler(IOException.class)` 可以处理被包装成 IllegalStateException(cause=IOException) 的异常——但若外层异常自身有更近的 handler，会先选外层。ExceptionHandlerExceptionResolver 返回的 MAV 为空和返回 null 语义不同：空 MAV 表示“已处理并写响应”，null 表示“此 resolver 不处理，继续下一个”；如果 @ExceptionHandler 方法抛出新异常且不在当前异常原因链中，resolver 只记录 warn 并继续下一个/让原异常传播，不要在异常处理方法里抛业务异常期望被同一链再解析。

下图把异步请求的状态与重派发画成状态机，因为它与“一次请求生命周期”的常规路径不同，也包含超时、错误、完成后 dispatch 的失败边界；图中对应 WebAsyncManager 的 NOT_STARTED→ASYNC_PROCESSING→RESULT_SET 和拦截器/线程上下文边界。它与图 2 的端到端流程互补：图 2 回答“同步请求怎么走”，图 3 回答“异步请求进入哪个状态、何时重派发、哪些上下文会丢”。

![图 3 · WebAsyncManager 状态机与异步重派发边界](09-SpringMVC请求处理-figs/fig3-mvc-async.png)

## 七、异步请求：WebAsyncManager、Callable/DeferredResult 与重派发

RequestMappingHandlerAdapter.invokeHandlerMethod 在调用前通过 `WebAsyncUtils.getAsyncManager(request)` 设置 AsyncWebRequest（StandardServletAsyncWebRequest，超时取 asyncRequestTimeout）、taskExecutor、callableInterceptors/deferredResultInterceptors；返回值若是 Callable/WebAsyncTask/DeferredResult/CompletionStage/ListenableFuture，对应的 return value handler 调 WebAsyncManager.startCallableProcessing/startDeferredResultProcessing（ResponseBodyEmitter/SseEmitter/StreamingResponseBody 走 ResponseBodyEmitterReturnValueHandler/StreamingResponseBodyReturnValueHandler，也在 async 模式下写响应）；WebAsyncManager 状态机 NOT_STARTED→ASYNC_PROCESSING→RESULT_SET，startAsyncProcessing 记录 concurrentResultContext（mavContainer 等）并 asyncWebRequest.startAsync()；setConcurrentResultAndDispatch 在 ASYNC_PROCESSING→RESULT_SET 的 CAS 成功后写 concurrentResult、调拦截器 postProcess，若 asyncWebRequest.isAsyncComplete() 为 false 则 asyncWebRequest.dispatch() 触发 Servlet 异步派发；重复设置结果会被忽略并 debug；超时/错误/完成分别触发 timeout/error/completion 回调链（DeferredResult 超时可自定义 onTimeout；Callable/WebAsyncTask 超时抛 AsyncRequestTimeoutException→503）；AsyncTaskMethodReturnValueHandler 设置 WebAsyncTask 的 beanFactory 并启动 callable；DeferredResultMethodReturnValueHandler 把 ListenableFuture/CompletionStage 适配成 DeferredResult。

```java
private void setConcurrentResultAndDispatch(@Nullable Object result) {
    Assert.state(this.asyncWebRequest != null, "AsyncWebRequest must not be null");
    synchronized (WebAsyncManager.this) {
        if (!this.state.compareAndSet(State.ASYNC_PROCESSING, State.RESULT_SET)) {
            if (logger.isDebugEnabled()) {
                logger.debug("Async result already set: [" + this.state.get() + "], " +
                        "ignored result for " + formatUri(this.asyncWebRequest));
            }
            return;
        }

        this.concurrentResult = result;
        if (logger.isDebugEnabled()) {
            logger.debug("Async result set for " + formatUri(this.asyncWebRequest));
        }

        if (this.asyncWebRequest.isAsyncComplete()) {
            if (logger.isDebugEnabled()) {
                logger.debug("Async request already completed for " + formatUri(this.asyncWebRequest));
            }
            return;
        }

        if (logger.isDebugEnabled()) {
            logger.debug("Performing async dispatch for " + formatUri(this.asyncWebRequest));
        }
        this.asyncWebRequest.dispatch();
    }
}
```

异步时序：① 初始请求线程：DispatcherServlet 正常 getHandler、applyPreHandle，ha.handle 启动 async 后返回；DispatcherServlet.doDispatch 检测 asyncManager.isConcurrentHandlingStarted() 为 true → return；finally 中不清理 multipart（记录 asyncManager.setMultipartRequestParsed(true)），调 mappedHandler.applyAfterConcurrentHandlingStarted（只通知 AsyncHandlerInterceptor.afterConcurrentHandlingStarted），不调 postHandle/afterCompletion；② 结果就绪后 asyncWebRequest.dispatch()，Servlet 容器重新 dispatch 到 DispatcherServlet：再次 doService/doDispatch，再次 getHandler/applyPreHandle；RequestMappingHandlerAdapter.invokeHandlerMethod 检测 asyncManager.hasConcurrentResult()，用 concurrentResultContext 中保存的 ModelAndViewContainer、清除 concurrentResult、invocableMethod.wrapConcurrentResult(result)（结果为 Throwable 时 ConcurrentResultHandlerMethod 直接抛它，由异常解析链处理）；随后正常 postHandle/render/afterCompletion；③ 失败/异常在重派发时由 processHandlerException 解析；④ 若初始请求中 handler 返回结果同步已完成（Callable 被直接执行等）但 async 仍已启动，也按 async 流程；WebAsyncTask/Callable 的默认 taskExecutor 在 MVC 未配置时为 SimpleAsyncTaskExecutor（每次新建线程，MvcSimpleAsyncTaskExecutor 会 warn），应通过 configureAsyncSupport 配置有界 ThreadPoolTaskExecutor；⑤ ResponseBodyEmitter 支持多次写/SseEmitter（text/event-stream、发送 events、timeout/completion 回调），StreamingResponseBody 在 async 线程写 OutputStream，写完需 flush/close；⑥ 线程上下文陷阱：SecurityContextHolder、TransactionSynchronizationManager/TransactionAspectSupport.transactionInfoHolder、RequestContextHolder（默认非 inheritable）、AopContext、LocaleContextHolder、MDC 都是 ThreadLocal，不自动进入异步线程；需要时手动传递/用 DelegatingSecurityContext&#42;、RequestContextFilter 配置 inheritable 等（Spring Security 6 默认不继承）；@Transactional 在异步线程需重新开启事务（REQUIRES_NEW 不会自动传播）；@Async 返回 Future/CompletableFuture 与 MVC 的 Callable/DeferredResult 不同；@Controller 方法返回 CompletableFuture 由 MVC 适配；Servlet 容器线程池和 MVC taskExecutor 分别管理；不要在异步线程访问 request scope Bean（ScopedProxyMode request Bean 会抛 BeanCreationException/IllegalStateException）。

## 八、默认值、排障、面试速答与写在最后

### 8.1 默认值速查

- **DispatcherServlet**：initStrategies 顺序 multipart→locale→theme→handlerMappings→handlerAdapters→handlerExceptionResolvers→requestToViewNameTranslator→viewResolvers→flashMapManager；doDispatch：checkMultipart→getHandler→noHandlerFound→getHandlerAdapter→GET/HEAD lastModified→applyPreHandle→handle→async 检测→applyDefaultViewName→applyPostHandle→processDispatchResult→finally async afterConcurrentHandlingStarted 或 cleanup multipart；throwExceptionIfNoHandlerFound=false 默认 404；processHandlerException 清 Content-Type/Disposition/resetBuffer、按序 resolver、空 MAV 返回 null、无 resolver 重抛；processDispatchResult 渲染后 triggerAfterCompletion(null)；异常在 processDispatchResult 外抛时外层 catch 触发 afterCompletion(ex)；render locale→viewResolvers→view.render，MAV status 同步到 response；HandlerExecutionChain：preHandle 正序（false→triggerAfterCompletion(null)，只回调已成功的）、postHandle 逆序、afterCompletion 逆序（异常记日志）、async afterConcurrentHandlingStarted 逆序（仅 AsyncHandlerInterceptor）。
- **HandlerMapping**：RequestMappingHandlerMapping 默认 PathPatternParser（defaultPatternParser=true）、useTrailingSlashMatch=false、suffix 模式废弃且与 PathPatternParser 冲突；isHandler=hasAnnotation(Controller.class)（@RestController 元注解）；getMappingForMethod=method @RequestMapping 或 @HttpExchange（互斥，多注解取第一个并 warn）+类级 combine；isEmptyMapping→路径 ""/"/"；addPathPrefix；initHandlerMethods 扫描 bean（processCandidateBean getType 不提前实例化）→MethodIntrospector.selectMethods→registerHandlerMethod；HandlerMethod.createWithResolvedBean、AopUtils.selectInvocableMethod、bridge 方法；lookupHandlerMethod：直接路径→全部；按 RequestMappingInfo.compareTo（HEAD 先方法；pattern→params→headers→consumes→produces→methods→custom）；并列抛 IllegalStateException("Ambiguous handler methods mapped...")（CORS 预检多配置返回 PREFLIGHT_AMBIGUOUS_MATCH）；handleNoMatch：方法不匹配 OPTIONS 返回内置 HttpOptionsHandler，否则 405；consumes→415；produces→406；params→UnsatisfiedServletRequestParameterException；handleMatch 写 URI/matrix 变量、best pattern、producible media、Observation path pattern；RequestMappingInfo.getMatchingCondition：methods→params→headers→consumes→produces→paths→custom。
- **HandlerAdapter**：RequestMappingHandlerAdapter.supportsInternal 恒 true（HandlerMethod）；afterPropertiesSet 扫描 ControllerAdvice（ModelAttribute/InitBinder/RequestBody/ResponseBodyAdvice）→消息转换器（无则 ByteArray/String/Form）→argumentResolvers/initBinderArgumentResolvers/returnValueHandlers Composite→MethodValidator（Bean Validation）；默认参数解析器顺序见正文（@RequestParam/@PathVariable/@MatrixVariable/ModelAttribute/RequestBody/RequestPart/RequestHeader/CookieValue/Value/SessionAttribute/RequestAttribute→类型类→custom→Principal/RequestParam(true)/ModelAttribute(true) 兜底）；InvocableHandlerMethod.getMethodArgumentValues：providedArgs→resolver.supportsParameter→resolve→校验；doInvoke Kotlin suspend/Flow+reflection+unwrap ITE；ServletInvocableHandlerMethod.invokeAndHandle：@ResponseStatus（sendError/setStatus）、return null 条件标记 handled、returnValueHandlers；RequestResponseBodyMethodProcessor：@RequestBody→readWithMessageConverters→binder/validate→MethodArgumentNotValidException；handleReturnValue→requestHandled true、ProblemDetail status/instance/interceptor、writeWithMessageConverters（预置 Content-Type 或 Accept+produces+转换器，415/406/500 异常）。
- **返回值/消息**：默认顺序：ModelAndView→Model→View→ResponseBodyEmitter→StreamingResponseBody→ResponseEntity→HttpHeaders→Callable→DeferredResult→WebAsyncTask→ModelAttribute(false)→ResponseBody→ViewName→Map→custom→ModelAndViewResolver 或 ModelAttribute(true)；@RestController=@Controller+@ResponseBody；ResponseEntity→HttpEntityMethodProcessor；ResponseBodyAdvice/RequestBodyAdvice；ProblemDetail RFC 9457（6.2）；FragmentsRendering 6.2；@ResponseStatus；ModelAndView/String/void/Model/Map 走视图；RequestToViewNameTranslator 为 void 推导视图名；ModelFactory（@ModelAttribute/@SessionAttributes/FlashMap）；getModelAndView updateModel→requestHandled 返回 null→viewName/view/model/status→RedirectAttributes flash 进 output FlashMap。
- **视图/配置**：InternalResourceView expose model→exposeHelpers→prepareForRendering（forward: 前缀）→RequestDispatcher include/forward；RedirectView createTargetUrl（模板变量/contextRelative/propagateQueryParams/exposeModelAttributes）→updateTargetUrl→saveOutputFlashMap→sendRedirect（302/303）；FlashMapManager 默认 SessionFlashMapManager，doService retrieveAndUpdate 取 input flash 并置 output flash；RedirectAttributes addAttribute→query、addFlashAttribute→flash；@EnableWebMvc→DelegatingWebMvcConfiguration（收集 WebMvcConfigurer）；WebMvcConfigurationSupport 注册 mapping order 0/adapter/exception resolvers/mvcViewResolver 等；WebMvcConfigurer hooks（interceptors/pathMatch/resources/converters/argument/return/handlerExceptionResolvers/asyncSupport/cors/viewControllers/viewResolvers/formatters/errorResponseInterceptors/validator/messageCodesResolver）；Boot WebMvcAutoConfiguration 在无 WebMvcConfigurationSupport 时生效，@EnableWebMvc 会关闭 Boot MVC 默认。
- **异常**：ExceptionHandlerExceptionResolver（本地 controller→ControllerAdvice；isApplicableToBeanType；ExceptionHandlerMethodResolver.resolveExceptionMapping 异常类→cause 链递归、produces/Accept 媒体匹配、ExceptionDepthComparator 深度比较；@ExceptionHandler(produces=...) 6.2；invokeAndHandle 异常方法抛新异常只 warn/继续；handled→empty MAV）；ResponseStatusExceptionResolver（@ResponseStatus/ResponseStatusException→sendError→empty MAV）；DefaultHandlerExceptionResolver（6.2 ErrorResponse 优先+专门 handleErrorResponse；405/415/406/400/404/503/500 等映射；NoHandlerFoundException 仅 throw 开关；NoResourceFoundException/HandlerMethodValidationException/MethodValidationException 6.2 等）；resolver 顺序 Composite 默认 LOWEST_PRECEDENCE；无 resolver→原异常重抛；ModelAndViewDefiningException 直接 MAV；exMv.isEmpty() 挂 EXCEPTION_ATTRIBUTE 返回 null；错误视图可 ${exception}。
- **异步**：WebAsyncManager 状态机 NOT_STARTED→ASYNC_PROCESSING→RESULT_SET；startCallableProcessing（Callable/WebAsyncTask；timeout/interceptors；startAsync；concurrentResultContext=mavContainer）；startDeferredResultProcessing（DeferredResult/CompletionStage/ListenableFuture；timeout/error/completion handlers；setResultHandler→postProcess→setConcurrentResultAndDispatch）；setConcurrentResultAndDispatch CAS RESULT_SET，重复忽略，asyncComplete 直接 return，否则 asyncWebRequest.dispatch()；ResponseBodyEmitter/SseEmitter/StreamingResponseBody；初始 dispatch 返回前 finally applyAfterConcurrentHandlingStarted；重派发 RMHA hasConcurrentResult→getConcurrentResult/context→clear→wrapConcurrentResult→invokeAndHandle；默认 MVC async executor 是 SimpleAsyncTaskExecutor（warn），配置 AsyncSupportConfigurer；超时 AsyncRequestTimeoutException（Default resolver 503）；ThreadLocal（SecurityContext/事务/AopContext/RequestContextHolder/MDC）不传播；异步线程不要访问 request scoped bean；@Async 与 MVC async 不同。

### 8.2 排障清单

- **404/405/415/406/400 定位**：404：是否扫描到 controller（@Controller/@RestController、组件扫描包、@RequestMapping 类/方法路径组合、context-path/servlet mapping、PathPatternParser 与 Ant 语法差异、末尾斜杠 useTrailingSlashMatch=false、spring.mvc.servlet.path），静态资源是否被 resource handler 接管（NoResourceFoundException）；NoHandlerFoundException 需要 throwExceptionIfNoHandlerFound=true（否则直接 404 无异常日志）；405 HttpRequestMethodNotSupportedException 看 Allow 头/方法是否匹配（HEAD/OPTIONS 处理、@RequestMapping(method)/@GetMapping 等）；415 HttpMediaTypeNotSupportedException 看请求 Content-Type 与 consumes/@RequestBody converter 是否可读（缺 Jackson、表单/JSON 不匹配、@RequestBody 但 Content-Type 缺失）；406 HttpMediaTypeNotAcceptableException 看 Accept 与 produces/converter 可写类型/ResponseEntity 的 Content-Type；400 看 MissingServletRequestParameterException/MissingPathVariableException（500，服务器配置错误）/MethodArgumentNotValidException/HandlerMethodValidationException/HttpMessageNotReadableException/TypeMismatchException/UnsatisfiedServletRequestParameterException；参数名缺失可能抛 IllegalArgumentException/IllegalStateException（需 -parameters/显式 name/argNames），不是 400。
- **接口返回 404/字符串变成视图名/对象被当模型属性**：@RestController 还是 @Controller+@ResponseBody；@ResponseBody 在类上（@RestController 已含）；ResponseEntity 直接在返回类型上用 HttpEntityMethodProcessor；返回 String 在 @Controller 中是 view name（redirect:/forward: 前缀），要 JSON 加 @ResponseBody 或返回 ResponseEntity；返回 ModelAndView/Model/Map 走视图/model 渲染，不是 JSON；void 无 @ResponseBody 经 RequestToViewNameTranslator 推导视图名（可能 404）；@ModelAttribute 对象进 model 渲染；@ResponseBody 与 ViewResolver 同时配置时仍由 ServletInvocableHandlerMethod 的 handled 标志跳过视图渲染；ResponseEntity body 需要 HttpMessageConverter（Jackson 等）；@ResponseStatus(reason) 走 sendError 产生容器错误页/重定向而非写正文；@RestControllerAdvice 异常 handler 返回对象会写 JSON（@ResponseBody 元注解）；@ControllerAdvice 返回 String 可能仍是 view name（除非 @ResponseBody），注意 406/HTML 误返回。
- **异常没被处理/被其他 resolver 吞掉/状态码不对**：检查 @ExceptionHandler 所在类是否 Spring Bean、@ControllerAdvice 作用范围（basePackages/assignableTypes/annotations）、异常类型继承与 @ExceptionHandler 声明（精确匹配/父类），6.2 还会沿 getCause() 找原因（包装异常时异常类型可能不是你想的那个）；@ExceptionHandler(produces=...) 与 Accept 不匹配会落到默认/500；本地 controller 的 @ExceptionHandler 优先于全局 advice；ExceptionHandlerExceptionResolver 本身在 resolver 顺序中靠前，但默认 DefaultHandlerExceptionResolver 可能把未匹配异常映射成 4xx/5xx；ErrorResponse（如 ResponseStatusException/HttpMessageNotReadableException 6.2）会被 Default resolver 的 ErrorResponse 分支优先处理；ResponseStatusExceptionResolver 只处理 ResponseStatusException 和带 @ResponseStatus 的异常类；DefaultHandlerExceptionResolver 不处理自定义业务异常（返回 null → 后续容器/Boot /error）——需要自己的 @ExceptionHandler/@ControllerAdvice 或 HandlerExceptionResolver；@ExceptionHandler 方法签名不对（JoinPoint/参数不支持/返回类型无 handler）会在解析器层报错；@ExceptionHandler 方法抛新异常且不在原因链则只 warn 后继续下一个 resolver；ModelAndViewDefiningException 被直接处理不走 resolver；processHandlerException 会清掉旧 Content-Type/Disposition/response buffer，但已 committed 则无法重置（检查是否在异常前已写 body/forward）；ResponseStatusException reason 可为空；@ResponseStatus 在异常类上不会触发 @ExceptionHandler 流程；拦截器 afterCompletion 的异常参数通常为 null（异常已解析）而非原异常。
- **参数绑定/校验/日期格式**：@RequestParam 缺失默认 400，required=false+Optional/@Nullable/默认值 defaultValue 才可缺省；@RequestBody required 默认 true；@ModelAttribute 绑定字段/属性编辑器/@InitBinder（全局 advice 先于 controller 局部）；BindingResult/Errors 必须紧跟被校验模型参数，顺序不对抛 IllegalStateException；@Valid/@Validated 在参数/字段；Bean Validation 校验器用 WebMvcConfigurer.getValidator/spring.mvc 配置；@DateTimeFormat/@NumberFormat/自定义 Converter/Formatter 注册 addFormatters；@RequestParam Map&lt;String,String&gt; 拿全部参数，@RequestHeader Map/@CookieValue；@PathVariable 名与占位符/@MatrixVariable 分号语法；路径变量含 . 被截断考虑 PathMatchConfigurer.setUseSuffixPatternMatch(false)/PathPattern 默认不会截断（Ant 旧版会）；@JsonFormat 由 Jackson converter 处理（Boot 默认）；@RequestBody + @Valid 校验失败抛 MethodArgumentNotValidException（默认 400，消息/字段错误取 BindingResult）；Spring 6.2 方法参数校验用 HandlerMethodValidationException（@Validated 在控制器类上触发方法级校验），需配合 MethodValidationPostProcessor? MVC 用 MethodValidator 自带，非 controller 的 @Validated service 仍需要 Bean Validation AOP；Kotlin suspend 需要额外参数解析/协程支持。
- **视图/重定向/FlashMap 坑**：InternalResourceView forward 之后 response 不能随意再写；Controller 返回 "redirect:/url" 仅重定向，addFlashAttribute 需要注入 RedirectAttributes 或 ModelAndView 的 RedirectAttributes（Model 中）；flash 存储默认 session，集群需 SessionRepository/cookie FlashMapManager 或粘性会话；RedirectAttributes.addAttribute 是 query 参数（URI 模板直接替换），addFlashAttribute 是服务端暂存、重定向后一次读取；目标 URL 若含 {var}/encode 需模型属性或 URI 变量；ModelAndView.clear() 后不渲染（@ModelAttribute 方法抛出 ModelAndViewDefiningException 常见）；ContentNegotiatingViewResolver 和 @ResponseBody 互斥；JSP/模板路径前缀后缀（spring.mvc.view.prefix/suffix 仅 Boot 默认 InternalResourceViewResolver）；@Controller 返回与请求路径同名视图可能由 RequestToViewNameTranslator 推导；forward: 前缀保留浏览器 URL，redirect: 改变 URL；@SessionAttributes 与 @ModelAttribute 需匹配 SessionStatus.setComplete；重定向后 flash 被 retrieveAndUpdate 读取并清除，刷新页面不保留。
- **拦截器/CORS/异步**：拦截器只对经 DispatcherServlet 且已匹配 handler 的请求生效（静态资源是否被 resource handler 也经过拦截器？ResourceHttpRequestHandler 由 resourceHandlerMapping 的 ResourceUrlProvider 处理，拦截器注册到特定 HandlerMapping/PathPattern）；addInterceptors(registry.addInterceptor(...).addPathPatterns(...)) 的 include/exclude 路径用 PathPattern/Ant；preHandle 返回 false 记得自己写 response 或 sendError 否则空 200；postHandle 对 @ResponseBody 已在 handler 内写响应、视图为 null，仍会执行（可改 header? 已写可能无效）；afterCompletion 只在 preHandle 成功过的拦截器；异常被解析后 afterCompletion ex 参数为 null（要看原异常从 request EXCEPTION_ATTRIBUTE/resolver 取）；CORS 预检被 AbstractHandlerMapping 的 CorsProcessor/PreFlightHandler 拦截，未配置 addCorsMappings/@CrossOrigin 会 403/405；异步：Callable/DeferredResult 默认线程池简单异步，配置 WebMvcConfigurer.configureAsyncSupport（taskExecutor/timeout/interceptors）；超时→503 默认（AsyncRequestTimeoutException 经 Default resolver）；异步重派发再次经过 filter/interceptor，注意幂等；@Transactional/SecurityContext/RequestContextHolder 在异步线程丢失，SecurityContextHolderFilter 需 DelegatingSecurityContextCallable/WebAsyncManager 的 CallableProcessingInterceptor/DeferredResultProcessingInterceptor 传递；@Async 与 Callable 混用会二次线程切换；ResponseBodyEmitter 超时/完成前不能关闭 response；Servlet 容器 async 超时与 MVC asyncRequestTimeout、DeferredResult.setTimeout 生效优先级；StreamingResponseBody 写入异常/客户端断开要处理；异步异常在重派发进入 processHandlerException，初始 dispatch 的 afterCompletion 不在初始线程执行，afterConcurrentHandlingStarted 只通知异步拦截器。

### 8.3 面试速答

| 问题 | 答案要点 |
|---|---|
| DispatcherServlet 一次请求流程？ | onRefresh→initStrategies（multipart/locale/theme/handlerMappings/handlerAdapters/handlerExceptionResolvers/requestToViewNameTranslator/viewResolvers/flashMapManager）；doService 放 context/locale/theme/FlashMap、parseAndCache 路径；doDispatch：checkMultipart→getHandler（遍历 mappings 返回 HandlerExecutionChain）→noHandlerFound（throw 开关，默认 404）→getHandlerAdapter→GET/HEAD lastModified/304→applyPreHandle→ha.handle→async 检测（是则 return/afterConcurrentHandlingStarted）→applyDefaultViewName→applyPostHandle→异常捕获→processDispatchResult（ModelAndViewDefiningException 直接用 MAV；否则 processHandlerException 清 Content-Type/Disposition/resetBuffer 后按序 resolver；空 MAV 挂 EXCEPTION_ATTRIBUTE 返回 null；无 resolver 重抛；非空→补默认 view name/error attrs→render）→render（LocaleResolver→ViewResolver→view.render→MAV status）→afterCompletion(null)；渲染/解析抛异常外层 catch 触发 afterCompletion(ex)；拦截器 pre 正序/post 逆序/after 逆序（仅成功的 pre，异常日志），async afterConcurrentHandlingStarted。 |
| HandlerMapping 与匹配优先级？ | RequestMappingHandlerMapping 默认 PathPatternParser、trailingSlashMatch=false、suffix 不支持；isHandler=@Controller（@RestController 含）；getMappingForMethod：方法 @RequestMapping/@HttpExchange（互斥）+类级 combine、空映射→“/”、pathPrefix；initHandlerMethods 扫描 bean（不提前实例化）→MethodIntrospector→register；lookup：直接路径→全部；RequestMappingInfo.getMatchingCondition：methods→params→headers→consumes→produces→paths→custom；compareTo：HEAD 先方法，否则 pattern→params→headers→consumes→produces→methods→custom；并列抛 Ambiguous Exception（CORS 预检多配置 PREFLIGHT_AMBIGUOUS_MATCH）；handleNoMatch：OPTIONS 方法不匹配返回 HttpOptionsHandler，否则 405；consumes 415；produces 406；params UnsatisfiedServletRequestParameterException；handleMatch 写 URI/matrix/best pattern/producible media/Observation path；handleNoMatch 返回 null→404。 |
| 参数解析与返回值处理？ | RMHA.afterPropertiesSet 扫描 ControllerAdvice→消息转换器（默认 ByteArray/String/Form）→argument/initBinder/returnComposite→MethodValidator；默认参数解析器：@RequestParam/@RequestParamMap/@PathVariable/Map/@MatrixVariable/Map/ModelAttribute(false)/RequestBody/RequestPart/RequestHeader/Map/CookieValue/Value/SessionAttribute/RequestAttribute→类型类（ServletRequest/Response、HttpEntity、RedirectAttributes、Model、Map、Errors、SessionStatus、UriComponentsBuilder、Kotlin）→自定义→Principal/RequestParam(true)/ModelAttribute(true)；InvocableHandlerMethod：providedArgs→supportsParameter→resolve→校验→doInvoke（Kotlin suspend/反射/ITE 解包）；ServletInvocableHandlerMethod：@ResponseStatus→null/请求未修改/ResponseStatus/handled 短路；return handlers 顺序：MAV/Model/View/ResponseBodyEmitter/Streaming/ResponseEntity/HttpHeaders/Callable/DeferredResult/WebAsyncTask/ModelAttribute(false)/ResponseBody/ViewName/Map/custom/fallback；@RequestBody→readWithMessageConverters→binder/validate→MethodArgumentNotValidException；@ResponseBody→requestHandled true、ProblemDetail 6.2、writeWithMessageConverters（Content-Type 或 Accept+produces+converter、415/406/500）；@RestController 含 @ResponseBody；ResponseEntity→HttpEntityMethodProcessor；String 在 @Controller 是 view name。 |
| 视图/重定向/FlashMap 与 WebMvc 配置？ | getModelAndView：updateModel→requestHandled null→MAV(viewName/view/model/status)→RedirectAttributes flash 进 output FlashMap；DispatcherServlet.render：locale→viewResolvers→view.render，MAV status；InternalResourceView expose model→exposeHelpers→prepareForRendering（forward:）→RequestDispatcher include/forward；RedirectView createTargetUrl（URI 模板/contextRelative/propagateQueryParams/exposeModelAttributes）→updateTargetUrl→saveOutputFlashMap→sendRedirect 302/303；doService retrieveAndUpdate FlashMap→input/output attrs；RedirectAttributes addAttribute=query/addFlashAttribute=flash，默认 SessionFlashMapManager；@EnableWebMvc→DelegatingWebMvcConfiguration 收集 WebMvcConfigurer；WebMvcConfigurationSupport 注册 mapping(order 0)/adapter/exception resolvers/mvcViewResolver 等；Boot 无 WebMvcConfigurationSupport 时自动配置 MVC，@EnableWebMvc 会关闭它，推荐 WebMvcConfigurer。 |
| 异常处理链？ | processHandlerException 清 Content-Type/Disposition/resetBuffer（未提交）→按序 HandlerExceptionResolvers；ExceptionHandlerExceptionResolver（本地 controller @ExceptionHandler→ControllerAdvice applicable；6.2 ExceptionHandlerMethodResolver 异常类→cause 递归、produces/Accept 媒体、ExceptionDepthComparator；handler 抛新异常 warn/继续；handled→empty MAV；否则 MAV/model/status/flash）；ResponseStatusExceptionResolver（@ResponseStatus/ResponseStatusException→sendError→empty MAV）；DefaultHandlerExceptionResolver（6.2 ErrorResponse 优先 handleErrorResponse；405/415/406/400/404/503/500；NoHandlerFoundException 需 throw 开关；NoResourceFoundException/HandlerMethodValidationException/MethodValidationException 6.2）；ModelAndViewDefiningException 直接 MAV；exMv.isEmpty 挂 EXCEPTION_ATTRIBUTE 返回 null；无 resolver 重抛；Default resolver 不处理自定义异常→@ControllerAdvice/@ExceptionHandler 或自定义 resolver；afterCompletion 通常 ex=null。 |
| 异步 MVC？ | WebAsyncManager 状态机 NOT_STARTED→ASYNC_PROCESSING→RESULT_SET；RMHA 给 asyncManager 设 AsyncWebRequest/taskExecutor/interceptors；Callable/WebAsyncTask→startCallableProcessing（timeout/interceptors/startAsync/concurrentResultContext=mavContainer）；DeferredResult/CompletionStage/ListenableFuture→startDeferredResultProcessing（timeout/error/completion handlers）；ResponseBodyEmitter/SseEmitter/StreamingResponseBody；setConcurrentResultAndDispatch CAS RESULT_SET（重复忽略、asyncComplete 返回）→asyncWebRequest.dispatch()；初始 doDispatch 检测 concurrentHandlingStarted 直接 return，finally applyAfterConcurrentHandlingStarted（仅 AsyncHandlerInterceptor，不 postHandle/afterCompletion）；重派发再 getHandler/preHandle，RMHA.hasConcurrentResult→getResult/context→clear→wrapConcurrentResult→invokeAndHandle→postHandle/render/afterCompletion；超时→AsyncRequestTimeoutException 503；默认 SimpleAsyncTaskExecutor 警告→configureAsyncSupport 配线程池；ThreadLocal（SecurityContext/事务/RequestContextHolder/AopContext/MDC）不传播，request scoped bean 不可用于异步线程；@Async 与 MVC async 不同。 |
| 6.2/常见问题？ | 6.2：PathPatternParser 默认、trailingSlashMatch 默认 false；@HttpExchange 支持（与 @RequestMapping 互斥）；FragmentsRendering；ProblemDetail RFC 9457/ErrorResponse；@ExceptionHandler produces 媒体类型选择/异常 cause 递归；HandlerMethodValidationException/MethodValidationException；NoResourceFoundException；DefaultHandlerExceptionResolver ErrorResponse 优先；ErrorResponse.Interceptor；WebMvcConfigurer.addErrorResponseInterceptors；Observation path pattern；异步拦截器/CompletionStage；Kotlin suspend/Flow 支持；常见：404/405/415/406/400 判定、未扫描/路径后缀/尾部斜杠/静态资源、String 返回视图名、缺 -parameters、BindingResult 位置、@Valid 与 @Validated、@ControllerAdvice 范围/原因链/媒体类型、@ExceptionHandler 返回 String 被当视图、ResponseStatus reason→sendError、拦截器 preHandle false 未写响应、CORS 预检、afterCompletion 异常参数、FlashMap 一次性/集群、异步线程上下文丢失/默认线程池/超时/re-dispatch 重复过滤器；与 SP1-SP8 连接：controller/advice 是容器 bean、AOP 代理 controller/@Transactional 自调用/事务边界、Filter/拦截器差异。 |

**写在最后**：SP9 的 Spring MVC 主线是 **DispatcherServlet 策略化调度（九大策略、doDispatch、HandlerExecutionChain 拦截器、processDispatchResult/render）→RequestMappingHandlerMapping 注册与匹配（@Controller 扫描、@RequestMapping/@HttpExchange 合并、RequestMappingInfo 条件与 compareTo、PathPattern、URI/matrix 变量、partial match 的 405/415/406）→RequestMappingHandlerAdapter 调用（参数解析器顺序、InvocableHandlerMethod 反射/Kotlin、@RequestBody/@ModelAttribute/校验）→返回值与消息转换（return handlers、@ResponseBody/@RestController/ResponseEntity、HttpMessageConverter/内容协商）→视图/重定向/FlashMap/WebMvcConfigurer→HandlerExceptionResolver 链（@ExceptionHandler 本地→ControllerAdvice、cause/媒体/深度、ResponseStatus、Default 异常映射）→WebAsyncManager 异步重派发**。

下一篇 SP10 进入 **Spring Boot 自动配置**：@SpringBootApplication/@EnableAutoConfiguration/AutoConfigurationImportSelector/spring.factories 与 `AutoConfiguration.imports`、条件装配（@ConditionalOnClass/Bean/MissingBean/Property 等）、配置属性绑定 @ConfigurationProperties/Binder、WebMvcAutoConfiguration/DataSourceAutoConfiguration/TransactionAutoConfiguration 如何与 SP1–SP9 的容器、AOP、事务、MVC 对接、以及自动配置排斥/顺序/调试（ConditionEvaluationReport）。

> **本文校验**：Spring Framework 6.2.19（tag v6.2.19，commit 6214ae8bd02c2ed7ab382bb8d16a9cc6de49522；Java 17+，Jakarta EE 命名空间）；代码片段来自 6.2.19 源码节选，依据包括 DispatcherServlet、HandlerExecutionChain、HandlerInterceptor、AbstractHandlerMapping、AbstractHandlerMethodMapping、RequestMappingHandlerMapping、RequestMappingInfo、RequestMappingInfoHandlerMapping、RequestMappingHandlerAdapter、InvocableHandlerMethod、ServletInvocableHandlerMethod、RequestResponseBodyMethodProcessor、ExceptionHandlerExceptionResolver、ExceptionHandlerMethodResolver、ResponseStatusExceptionResolver、DefaultHandlerExceptionResolver、InternalResourceView、RedirectView、WebAsyncManager、WebMvcConfigurationSupport、DelegatingWebMvcConfiguration 等；默认值与行为以 6.2.19 源码为准。
