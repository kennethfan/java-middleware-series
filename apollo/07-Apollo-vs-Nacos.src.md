# Apollo 源码深挖 ⑦/7 · Apollo vs Nacos：两种配置分发哲学

**把 Apollo 2.5.3 与 Nacos 2.5.5 放在一起看，会发现它们不是"同一个配置中心的两个实现"，而是两种配置治理哲学：** Apollo 是**配置发布/治理平台**——以 `Namespace + Cluster + ReleaseKey` 快照为中心，发布 = 写 ConfigDB 的 `Release` + `ReleaseMessage`，Config Service 每个实例每 1s 扫描消息表，用 **HTTP 长轮询**（`DeferredResult`）通知客户端，客户端再用 `releaseKey` 拉 `/configs`（支持 304 与可选增量 `INCREMENTAL_SYNC`），本地带磁盘缓存/classpath 种子兜底（A3）；灰度是**父 Namespace 下建子 Cluster/Namespace 分支 + GrayReleaseRule（appId + IP/Label，无百分比）**，发布/合并/回滚/历史是独立链路（A4）；权限是 `Permission/Role/RolePermission/UserRole/ConsumerRole` 的 9 个 PermissionType 多级 RBAC，另有审计与 OpenAPI ConsumerToken（A5）；高可用是 Config Service 内嵌 Eureka/Meta + 每环境独立 ConfigDB + PortalDB/JDBC Session，同城双机房共享 ConfigDB/PortalDB（A6）。**Nacos 2.5.5 是"注册中心 + 配置中心"一体化**——配置模型是 `Namespace(tenant) + Group + dataId + content + md5`（`ConfigInfo/ConfigInfoBase`），发布 `ConfigOperationService.publishConfig` 写 DB（Beta/Tag 灰度分支写 gray 表）后发 `ConfigDataChangeEvent`；集群节点通过 **dump 到本地磁盘 + JVM `ConfigCacheService` 缓存** 承载读，变更通过 **gRPC 长连接订阅 `ConfigChangeBatchListenRequest` + `RpcConfigChangeNotifier` 推送 `ConfigChangeNotifyRequest`**（2.x 默认），HTTP 长轮询仍在（`LongPollingService` 异步、单线程调度、503 流控）作为兼容/回退；灰度只有 **Beta（`betaIps` 精确 IP）与 Tag（`Vipserver-Tag` 精确值）**，无内置百分比；权限是 `AuthFilter + @Secured + AuthPluginService SPI + RBAC`（`ROLE_ADMIN` 全局通过、`console/` 资源特例、资源通配符/动作匹配），`nacos.core.auth.enabled` 默认 **false**；一致性按数据分 AP/CP——临时实例走 **Distro**（AP 最终一致，1s 同步/5s 校验/3s 重试），持久实例与服务/实例元数据走 **JRaft**（CP 多数派，配置在显式 `embeddedStorage` 时也有 `nacos_config` Raft 组，默认仍是外置 DB + 节点 dump/通知）。**纠正"Apollo 长轮询 vs Nacos UDP"的旧说法**：Nacos 2.5.5 服务发现与配置订阅推送都走 **gRPC 长连接**（端口 9848/9849），UDP 推送是 1.x 命名模块的旧机制；Apollo 不用 WebSocket/UDP，配置通知是 HTTP 长轮询 + DB 扫描。两者都是**最终一致**，不存在"推一定比拉更快"：Apollo 延迟取决于 1s 扫描+长轮询连接；Nacos 延迟取决于 DB 写/集群通知/节点 dump/gRPC 推送/重试。**功能上也不是等价替换**：Apollo 有 Release 快照、灰度分支合并回滚、应用/环境/集群多级权限、审计/OpenAPI 消费者；Nacos 有注册发现、Distro/JRaft 内置一致性、分组/命名空间、gRPC/HTTP 双通道、AuthPlugin SPI 和更轻的进程模型。迁移必须按"配置模型/灰度/权限/HA/客户端"逐项映射并双发/双订阅切流（N8 的迁移方法论同样适用反向迁移）。

> **系列说明**
>
> 「Java 常用中间件源码深挖」之 Apollo 子系列 7 篇（核心 5 + 扩展 2），本文第 7 篇（核心）：Apollo vs Nacos。**Apollo 服务端 2.5.3**（tag `v2.5.3`，commit `6ca3882a39b865b62415158eeac990629f61beb8`）+ **apollo-java 2.5.0**（tag `v2.5.0`，commit `04176ca6ad2a114ea9da0ef64a7535ae2f27a93d`）；**Alibaba Nacos 2.5.5**（tag `2.5.5`，commit `e3c8420a30f59286cb282856320f58785bb87591`），Nacos 侧事实以本仓库 N1–N8 已核对源码结论为准。A1 领域模型/Release、A2 ReleaseMessage/长轮询、A3 客户端缓存/容灾、A4 灰度分支/合并/回滚、A5 权限/审计/OpenAPI、A6 高可用/双机房；A7 做横向对比、选型与迁移。
>
> **先纠正七个误区**：① "Nacos 推送还是 UDP，Apollo 是长轮询所以 Apollo 慢"——Nacos 2.5.5 的配置通知主路径是 gRPC `ConfigChangeBatchListenRequest`/`ConfigChangeNotifyRequest`，HTTP `LongPollingService` 是兼容/回退，UDP 是 Nacos 1.x 命名旧机制；Apollo 长轮询在 ReleaseMessage 扫描到后立即 `setResult`，二者都最终一致，延迟看 DB/扫描/dump/gRPC 重试，不能简单说谁快。② "Nacos 不落本地文件、Apollo 只有客户端落盘"——Nacos 服务端每个节点 `ConfigCacheService` 把配置写本地磁盘（`ConfigDiskServiceFactory`）+ JVM `CacheItem`（盘满/配额会 FATAL 退出），默认外置 DB 下靠 DB+集群 dump 通知；Apollo 是客户端内置 `LocalFileConfigRepository` 磁盘缓存/classpath 种子，Config Service 的 `config-service.cache.enabled` 默认 false（服务端 JVM 缓存可选）。③ "Nacos 灰度更强/有百分比，Apollo 也有百分比"——Nacos 内置仅 `BetaGrayRule`（IP 精确）与 `TagGrayRule`（Vipserver-Tag 精确），无百分比；Apollo `GrayReleaseRuleItemDTO` 只有 `clientAppId + clientIpList/clientLabelList`，匹配为 appId 相等且 IP/Label 命中或 `*`，也无百分比/权重。百分比都要网关/客户端分流或扩展。④ "Apollo 权限和 Nacos 权限都能直接照搬"——Apollo 是 9 个 PermissionType + app/namespace/env/cluster 多级 TargetId + UserRole/ConsumerRole + OpenAPI ConsumerToken/限流/审计，`superAdmin` 是配置列表（SQL 种子 `apollo`）；Nacos 是 `AuthFilter/@Secured + AuthPluginService SPI + RBAC（ROLE_ADMIN、console/ 特例、资源通配+动作）`，`nacos.core.auth.enabled` 默认 false，开启后集群还需 identity key/value 等配置；角色/资源/动作/插件模型没有 1:1 对应，审计/OpenAPI 消费者体系也不同。⑤ "Apollo 和 Nacos 都是配置中心，HA 都靠 Raft/都一样"——Apollo 默认是 Config Service 内嵌 Eureka/Meta + 每环境独立 ConfigDB + PortalDB，配置一致性依赖 DB+1s `ReleaseMessageScanner`，同城双机房共享 DB；Nacos 是单一 Server 集群（命名+配置），临时实例 Distro AP、持久实例/元数据 JRaft CP，配置默认外置 DB 每节点 dump/通知（显式 `embeddedStorage` 才有 `nacos_config` Raft）；两者都没有跨机房多活复制，Raft 也不等于配置中心所有数据 CP。⑥ "从 Apollo 迁 Nacos 只要换 SDK 地址"——Apollo ReleaseKey/ReleaseHistory、灰度子 Namespace 分支的发布/合并/回滚、AppNamespace 公共/私有、应用/环境/集群 RBAC、Portal 审计/OpenAPI 在 Nacos 没有等价物；Nacos 的 namespace/group/dataId、Beta/Tag、AuthPlugin、命名发现也没有 Apollo 等价物；必须做配置映射、灰度按标签重建、发布流水线替代、权限/审计重建和双订阅切流。⑦ "Apollo 只做配置所以简单、Nacos 有注册中心所以复杂"——Apollo 另有 Portal/Admin/Config 三进程、PortalDB/ConfigDB、Eureka/Meta、JDBC Session、OpenAPI；Nacos 把注册+配置合在一套 Server，但引入 Distro/JRaft/gRPC 长连接、dump/磁盘配额、AuthPlugin；复杂度不在一条轴上，应按团队需要治理的能力选型。

---

## 一、总览：两种气质

| 维度 | Apollo 2.5.3 + apollo-java 2.5.0 | Nacos 2.5.5 |
|---|---|---|
| 定位 | 纯配置中心 + 强治理 Portal/OpenAPI；不含业务服务发现（内嵌 Eureka 只服务自身 Config/Admin 发现） | 注册中心 + 配置中心一体；gRPC 9848/9849/8848、Raft 7848；命名与配置共用 Server 集群 |
| 配置模型 | AppId/Env（独立 ConfigDB）/Cluster/Namespace；`Release` 是不可变快照（ReleaseKey/Configurations/IsAbandoned），`ReleaseHistory` 记录操作 | `Namespace(tenant)+Group+dataId`；`ConfigInfo`/`ConfigInfoBase` 存 content/md5/type/tenant/appName；灰度配置单独 gray 表（grayName） |
| 发布语义 | Admin 写 DB：更新 Items→生成 `Release`+`ReleaseMessage`；可按 Namespace 整包发布/回滚 Latest Active Release/灰度分支；ReleaseKey 不可变 | `ConfigOperationService.publishConfig` 写 DB（Beta/Tag 分支写 gray 表，正式 config 表；支持 CAS/MD5），发 `ConfigDataChangeEvent`；每个 dataId 独立发布，没有 ReleaseKey 快照对象 |
| 变更传播 | 每个 Config Service 每 1s 扫 `ReleaseMessage`（批量 500），触发本地监听器 → HTTP 长轮询 `NotificationControllerV2`（60s，`DeferredResult`）结束等待；客户端带 `releaseKey` 拉 `/configs`，304/可选 INCREMENTAL | 默认外置 DB：写入后 `AsyncNotifyService` 通知集群节点 + 本节点 dump；每节点 `DumpService`/`DumpProcessor` 把 DB 配置写磁盘+JVM `ConfigCacheService`；gRPC `ConfigChangeBatchListenRequest` 注册监听 + `RpcConfigChangeNotifier` 推 `ConfigChangeNotifyRequest`；HTTP 长轮询 `LongPollingService` 仍可用；embeddedStorage 时经 `nacos_config` Raft + `EmbeddedDumpService` 仅 leader dump |
| 客户端容错 | `RemoteConfigRepository` 内存 `m_configCache` + `LocalFileConfigRepository` 磁盘文件缓存（默认开）+ classpath 种子；失败保留旧值/重启读盘，A3 | 客户端 gRPC 订阅 + 推拉结合（N6），失败重连/全量拉取；客户端本地快照由 Nacos SDK 管理（服务端 dump 是每节点缓存，不等同客户端容错） |
| 灰度 | 父 Namespace 子分支 Cluster/Namespace + `GrayReleaseRule`（appId + IP/Label 或 `*`），分支 Release + 规则 `releaseId`；分支发布、合并主干、删分支、主干回滚联动（op 0..8）；无百分比 | 同一 dataId/group 的 gray 配置：`BetaGrayRule`（betaIps 列表，ClientIp 精确）优先、`TagGrayRule`（Vipserver-Tag 精确）次之；查询链 GrayRuleMatch 命中即返回；无分支 Release/合并回滚语义、无百分比 |
| 权限/审计/开放 | RBAC `Permission/Role/RolePermission/UserRole/ConsumerRole`，9 个 PermissionType，app/namespace/env/cluster 多级 target；`superAdmin` 配置（SQL 种子 `apollo`）；旧 Audit + 新 AuditLog/DataInfluence（Portal 包默认开）+ ConsumerAudit；OpenAPI `/openapi/v1` + ConsumerToken（sha256、过期/限流/429） | `AuthFilter/@Secured` + `AuthPluginService SPI` + 内置 `NacosRoleServiceImpl` RBAC（ROLE_ADMIN 全局通过、console/ 特例、资源通配/动作）；`nacos.core.auth.enabled` 默认 false；无 Apollo 式 PortalDB 审计/ConsumerToken OpenAPI 消费者体系（HTTP OpenAPI 走鉴权插件/账号 token） |
| HA/一致性 | Config Service 内嵌 Eureka/Meta（8080）+ Admin（8090）+ Portal（8070）；每环境独立 ConfigDB、PortalDB 共享；客户端 Meta 发现/随机 LB/长轮询重试；同城双机房共享 DB；无跨 ConfigDB 复制；DB HA 外部负责 | 单 Server 集群（奇数节点）；临时实例 Distro AP（同步 N-1，1s/5s/3s）；持久实例/服务/实例元数据 JRaft CP（10s 写等）；默认配置外置 DB + 每节点 dump/通知（无 config Raft 除非 embeddedStorage）；DB HA 外部负责；同城/多机房无内建复制 |
| 运维复杂度 | 多进程/多端口/两 DB/Eureka/Meta/JDBC Session/OpenAPI 治理；能力全但组件多 | 一套 Server 进程 + DB（或 embedded storage）+ gRPC 端口 + 可选 Raft/Distro；AuthPlugin/磁盘 dump/连接数需运维；无独立 Admin/Portal 进程与独立 PortalDB |

---

## 二、模型与发布语义：不可变 Release 快照 vs 当前 ConfigInfo

Apollo 的核心对象是 `Release`（`ReleaseKey/Name/AppId/ClusterName/NamespaceName/Configurations/Comment/IsAbandoned`）：一次发布生成一个完整、不可变的配置快照，客户端拉取和回滚、灰度都以 Release 为单位；`ReleaseHistory` 记录谁把哪个 Release 从什么状态改成什么操作（A1/A4）：

```java
public class Release extends BaseEntity {
  @Column(name = "`ReleaseKey`", nullable = false)
  private String releaseKey;

  @Column(name = "`Name`", nullable = false)
  private String name;

  @Column(name = "`AppId`", nullable = false)
  private String appId;

  @Column(name = "`ClusterName`", nullable = false)
  private String clusterName;

  @Column(name = "`NamespaceName`", nullable = false)
  private String namespaceName;

  @Column(name = "`Configurations`", nullable = false)
  @Lob
  private String configurations;

  @Column(name = "`Comment`", nullable = false)
  private String comment;

  @Column(name = "`IsAbandoned`", columnDefinition = "Bit default '0'")
  private boolean isAbandoned;
```

Nacos 的 `ConfigInfo` 继承 `ConfigInfoBase`（`id/dataId/group/content/md5/encryptedDataKey`），自身加 `tenant/appName/type`；每次查询按 dataId+group+tenant（+ip/tag 灰度）返回当前内容/类型/md5，查询链再进行灰度匹配（N6/N7）；它不是"发布快照"对象，灰度通过 gray 表 + grayName 承载：

```java
public class ConfigInfo extends ConfigInfoBase {
    
    static final long serialVersionUID = 3115358782431229202L;
    
    private String tenant;
    
    private String appName;
    
    private String type;
    
    public ConfigInfo() {
    }
    
    public ConfigInfo(String dataId, String group, String content) {
        super(dataId, group, content);
    }
    
    public ConfigInfo(String dataId, String group, String appName, String content) {
        super(dataId, group, content);
        this.appName = appName;
    }
    
    public ConfigInfo(String dataId, String group, String tenant, String appName, String content) {
        super(dataId, group, content);
        this.tenant = tenant;
        this.appName = appName;
    }
```

Nacos 发布 `ConfigOperationService.publishConfig`：先判 `betaIps` 非空 → 写 Beta 灰度并 `publishConfigGray(Beta)` 直接返回；再判 `configForm.tag` 非空 → 写 Tag 灰度（`Tag+tag`、priority `MAX_VALUE-1`）返回；正式发布则支持 `casMd5` CAS 插入/更新，失败抛冲突，成功后 `ConfigChangePublisher.notifyConfigChange(ConfigDataChangeEvent)` 并记 trace。注意 Beta/Tag 是**同一 dataId 的独立灰度记录**，不是独立分支 Release；Apollo 则是先建分支、改分支 Items、发布成分支 Release、设置规则 `releaseId`、最后可合并/回滚（A4）：

```java
        //formal publish
        if (StringUtils.isNotBlank(configRequestInfo.getCasMd5())) {
            configOperateResult = configInfoPersistService.insertOrUpdateCas(configRequestInfo.getSrcIp(),
                    configForm.getSrcUser(), configInfo, configAdvanceInfo);
            if (!configOperateResult.isSuccess()) {
                LOGGER.warn(
                        "[cas-publish-config-fail] srcIp = {}, dataId= {}, casMd5 = {}, msg = server md5 may have changed.",
                        configRequestInfo.getSrcIp(), configForm.getDataId(), configRequestInfo.getCasMd5());
                throw new NacosApiException(HttpStatus.INTERNAL_SERVER_ERROR.value(), ErrorCode.RESOURCE_CONFLICT,
                        "Cas publish fail, server md5 may have changed.");
            }
        } else {
            if (configRequestInfo.getUpdateForExist()) {
                configOperateResult = configInfoPersistService.insertOrUpdate(configRequestInfo.getSrcIp(),
                        configForm.getSrcUser(), configInfo, configAdvanceInfo);
            } else {
                try {
                    configOperateResult = configInfoPersistService.addConfigInfo(configRequestInfo.getSrcIp(),
                            configForm.getSrcUser(), configInfo, configAdvanceInfo);
                } catch (DataIntegrityViolationException ive) {
                    LOGGER.warn("[publish-config-failed] config already exists. dataId: {}, group: {}, namespaceId: {}",
                            configForm.getDataId(), configForm.getGroup(), configForm.getNamespaceId());
                    throw new ConfigAlreadyExistsException(
                            String.format("config already exist, dataId: %s, group: %s, namespaceId: %s",
                                    configForm.getDataId(), configForm.getGroup(), configForm.getNamespaceId()));
                }
            }
        }
        ConfigChangePublisher.notifyConfigChange(
                new ConfigDataChangeEvent(configForm.getDataId(), configForm.getGroup(), configForm.getNamespaceId(),
                        configOperateResult.getLastModified()));
        ConfigTraceService.logPersistenceEvent(configForm.getDataId(), configForm.getGroup(),
                configForm.getNamespaceId(), configRequestInfo.getRequestIpApp(), configOperateResult.getLastModified(),
                InetUtils.getSelfIP(), ConfigTraceService.PERSISTENCE_EVENT, ConfigTraceService.PERSISTENCE_TYPE_PUB,
                configForm.getContent());
        return true;
```

**语义差异**：Apollo 的原子单位是 Namespace 的 `Release`，一次发布覆盖整个 Namespace（properties/yaml 文件），回滚/灰度/历史引用同一 `ReleaseKey`；Nacos 的原子单位是 `dataId+group+namespace` 的一份 `ConfigInfo`（content 类型可 properties/yaml/json/xml/text 等），回滚/历史按配置版本而非 ReleaseKey，灰度是 gray 表的独立内容。把 Apollo 的一个 Namespace 映射为 Nacos 一个 dataId 时，多文件/多格式 Namespace 要拆分；反过来多个 Apollo Namespace 合并成一个 Nacos dataId 会改变发布原子性。

---

## 三、通知与缓存：DB 扫描+HTTP 长轮询 vs dump+节点缓存+gRPC 推送

Apollo 侧：`ReleaseMessageScanner` 每个 Config Service 一个单线程调度器，默认 1s 扫一次 `ReleaseMessage`，一次取 ID 大于 `maxIdScanned` 的前 500 条，有序发送给所有 `ReleaseMessageListener`，并记录 ID 空洞最多追踪 10 轮；Config Service 实例之间不通信，各自扫 DB，所以多实例天然并行，但 DB 扫描/查询随实例数线性增长（A2/A6）：

```java
  private void scanMessages() {
    boolean hasMoreMessages = true;
    while (hasMoreMessages && !Thread.currentThread().isInterrupted()) {
      hasMoreMessages = scanAndSendMessages();
    }
  }

  /**
   * scan messages and send
   *
   * @return whether there are more messages
   */
  private boolean scanAndSendMessages() {
    // current batch is 500
    List<ReleaseMessage> releaseMessages =
        releaseMessageRepository.findFirst500ByIdGreaterThanOrderByIdAsc(maxIdScanned);
    if (CollectionUtils.isEmpty(releaseMessages)) {
      return false;
    }
    fireMessageScanned(releaseMessages);
    int messageScanned = releaseMessages.size();
    long newMaxIdScanned = releaseMessages.get(messageScanned - 1).getId();
    // check id gaps, possible reasons are release message not committed yet or already rolled back
    if (newMaxIdScanned - maxIdScanned > messageScanned) {
      recordMissingReleaseMessageIds(releaseMessages, maxIdScanned);
    }
    maxIdScanned = newMaxIdScanned;
    return messageScanned == 500;
  }
```

Nacos 侧（默认外置 DB）：发布写 DB + `ConfigDataChangeEvent`，集群通过通知让各节点 `DumpService` 触发 dump；`DumpProcessor` 根据 `grayName` 决定读 gray 表还是正式 config 表，拼 `ConfigDumpEvent` 交给 `DumpConfigHandler.configDump`，最终由 `ConfigCacheService.dump/dumpWithMd5/dumpGray` 更新本地磁盘与 JVM 缓存（`DumpService` 另有启动全量/6h 全量、30s 增量 worker）：

```java
        ConfigDumpEvent.ConfigDumpEventBuilder build = ConfigDumpEvent.builder().namespaceId(tenant).dataId(dataId)
                .group(group).grayName(grayName).handleIp(handleIp);
        String type = "formal";
        if (StringUtils.isNotBlank(grayName)) {
            type = grayName;
        }
        LogUtil.DUMP_LOG.info("[dump] process {} task. groupKey={}", type, dumpTask.getGroupKey());
        
        if (StringUtils.isNotBlank(grayName)) {
            ConfigInfoGrayWrapper cf = configInfoGrayPersistService.findConfigInfo4Gray(dataId, group, tenant,
                    grayName);
            build.remove(Objects.isNull(cf));
            build.content(Objects.isNull(cf) ? null : cf.getContent());
            build.type(Objects.isNull(cf) ? null : cf.getType());
            build.encryptedDataKey(Objects.isNull(cf) ? null : cf.getEncryptedDataKey());
            build.lastModifiedTs(Objects.isNull(cf) ? lastModifiedOut : cf.getLastModified());
            build.grayName(grayName);
            build.grayRule(Objects.isNull(cf) ? null : cf.getGrayRule());
            return DumpConfigHandler.configDump(build.build());
        }
        
        ConfigInfoWrapper cf = configInfoPersistService.findConfigInfo(dataId, group, tenant);
        build.remove(Objects.isNull(cf));
        build.content(Objects.isNull(cf) ? null : cf.getContent());
        build.type(Objects.isNull(cf) ? null : cf.getType());
        build.encryptedDataKey(Objects.isNull(cf) ? null : cf.getEncryptedDataKey());
        build.lastModifiedTs(Objects.isNull(cf) ? lastModifiedOut : cf.getLastModified());
        return DumpConfigHandler.configDump(build.build());
```

Nacos `ConfigCacheService.isUptodate` 是服务端判断客户端 MD5 是否最新的核心：按 `groupKey + md5 + ip + tag + appLabels` 调 `getContentMd5`（内部会按灰度规则选出匹配 gray 的 md5，否则正式 md5）；gRPC 订阅处理器 `ConfigChangeBatchListenRequestHandler` 就调用它决定是否立即告诉客户端"变更"：

```java
    public static boolean isUptodate(String groupKey, String md5) {
        return isUptodate(groupKey, md5, null, null);
    }
    
    public static boolean isUptodate(String groupKey, String md5, String ip, String tag) {
        return isUptodate(groupKey, md5, ip, tag, null);
    }
    
    public static boolean isUptodate(String groupKey, String md5, String ip, String tag,
            Map<String, String> appLabels) {
        String serverMd5 = ConfigCacheService.getContentMd5(groupKey, ip, tag, appLabels);
        return StringUtils.equals(md5, serverMd5);
    }
```

Apollo 侧通知：`NotificationControllerV2.pollNotification` 先解析客户端 `notifications`（namespace→notificationId），组装 watch keys（含指定 cluster/dataCenter/default/public 等，A2），**先注册 `DeferredResult` 再检查最新 ReleaseMessage**，避免 check 与 register 之间丢通知；检查前 `entityManagerUtil.closeEntityManager()` 释放异步长轮询占用的 DB 连接；有更新立即 `setResult`，无更新则等到 60s 超时返回 304（A2）：

```java
    Multimap<String, String> watchedKeysMap =
        watchKeysUtil.assembleAllWatchKeys(appId, cluster, namespaces, dataCenter);

    Set<String> watchedKeys = Sets.newHashSet(watchedKeysMap.values());

    /**
     * 1、set deferredResult before the check, for avoid more waiting
     * If the check before setting deferredResult,it may receive a notification the next time
     * when method handleMessage is executed between check and set deferredResult.
     */
    deferredResultWrapper
        .onTimeout(() -> logWatchedKeys(watchedKeys, "Apollo.LongPoll.TimeOutKeys"));

    deferredResultWrapper.onCompletion(() -> {
      // unregister all keys
      for (String key : watchedKeys) {
        deferredResults.remove(key, deferredResultWrapper);
      }
      logWatchedKeys(watchedKeys, "Apollo.LongPoll.CompletedKeys");
    });

    // register all keys
    for (String key : watchedKeys) {
      this.deferredResults.put(key, deferredResultWrapper);
    }
```

Nacos 2.x gRPC 订阅：`ConfigChangeBatchListenRequestHandler` 把 `groupKey/md5/connectionId` 注册进 `ConfigChangeListenContext`，并立即用 `ConfigCacheService.isUptodate` 检查，不一致就返回 changeConfig；真正的推送在 `RpcConfigChangeNotifier`：监听 `LocalDataChangeEvent`，从 `ConfigChangeListenContext` 取监听连接，逐个构造 `ConfigChangeNotifyRequest` 交给 `RpcPushTask`（最大重试次数来自 `ConfigCommonConfig`），通过 gRPC 连接推送；这与 Apollo"LISTEN（HTTP 挂起）/按 key 存 DeferredResult/ReleaseMessage 扫描"在实现上完全不同，但都是通知+按需拉取：

```java
    public ConfigChangeBatchListenResponse handle(ConfigBatchListenRequest configChangeListenRequest, RequestMeta meta)
            throws NacosException {
        String connectionId = StringPool.get(meta.getConnectionId());
        String tag = configChangeListenRequest.getHeader(Constants.VIPSERVER_TAG);
        ParamUtils.checkParam(tag);
        ConfigChangeBatchListenResponse configChangeBatchListenResponse = new ConfigChangeBatchListenResponse();
        for (ConfigBatchListenRequest.ConfigListenContext listenContext : configChangeListenRequest.getConfigListenContexts()) {
            String groupKey = GroupKey2.getKey(listenContext.getDataId(), listenContext.getGroup(),
                    listenContext.getTenant());
            groupKey = StringPool.get(groupKey);
            
            String md5 = StringPool.get(listenContext.getMd5());
            
            if (configChangeListenRequest.isListen()) {
                configChangeListenContext.addListen(groupKey, md5, connectionId);
                boolean isUptoDate = ConfigCacheService.isUptodate(groupKey, md5, meta.getClientIp(), tag,
                        meta.getAppLabels());
                if (!isUptoDate) {
                    configChangeBatchListenResponse.addChangeConfig(listenContext.getDataId(), listenContext.getGroup(),
                            listenContext.getTenant());
                }
            } else {
                configChangeListenContext.removeListen(groupKey, connectionId);
            }
        }
        
        return configChangeBatchListenResponse;
        
    }
```

```java
    public void configDataChanged(String groupKey, String dataId, String group, String tenant) {
        
        Set<String> listeners = configChangeListenContext.getListeners(groupKey);
        if (CollectionUtils.isEmpty(listeners)) {
            return;
        }
        int notifyClientCount = 0;
        for (final String client : listeners) {
            Connection connection = connectionManager.getConnection(client);
            if (connection == null) {
                continue;
            }
            
            ConnectionMeta metaInfo = connection.getMetaInfo();
            String clientIp = metaInfo.getClientIp();
            
            ConfigChangeNotifyRequest notifyRequest = ConfigChangeNotifyRequest.build(dataId, group, tenant);
            
            RpcPushTask rpcPushRetryTask = new RpcPushTask(notifyRequest,
                    ConfigCommonConfig.getInstance().getMaxPushRetryTimes(), client, clientIp, metaInfo.getAppName());
            push(rpcPushRetryTask, connectionManager);
            notifyClientCount++;
        }
        Loggers.REMOTE_PUSH.info("push [{}] clients, groupKey=[{}]", notifyClientCount, groupKey);
    }
    
    @Override
    public void onEvent(LocalDataChangeEvent event) {
        String groupKey = event.groupKey;
        
        String[] strings = GroupKey.parseKey(groupKey);
        String dataId = strings[0];
        String group = strings[1];
        String tenant = strings.length > 2 ? strings[2] : "";
        
        configDataChanged(groupKey, dataId, group, tenant);
        
    }
```

Nacos 还保留 HTTP 长轮询 `LongPollingService`（`addLongPollingClient`：先比较 md5，无变化则 `AsyncContext` 挂起，`setTimeout(0)` 由自己控制、连接数超限延迟 1-3s 回 503，`allSubs` 队列）；2.5.5 的默认客户端主路径是 gRPC，HTTP 长轮询用于 HTTP API/旧客户端/兼容场景。**结论**：Apollo 的"推"是在长轮询连接上由服务端 `setResult` 完成的；Nacos 2.x 的"推"是 gRPC 连接上主动 `ConfigChangeNotifyRequest`，但两者都需要客户端在通知后拉取/校验内容，且都有重试/超时/全量兜底。

---

## 四、客户端容错与灰度能力：本地文件兜底 vs SDK 订阅快照

**Apollo 客户端**（A2/A3）：`RemoteConfigRepository` 内存 `m_configCache` + `trySync`，`onLongPollNotified` 把通知服务实例和 remoteMessages 放入线程池后强制 `trySync`；拉取 `/configs` 带 `releaseKey`，服务端 304 直接返回旧对象，200 覆盖缓存；失败走 `m_loadConfigFailSchedulePolicy` 退避并保留旧值。外层 `LocalFileConfigRepository` 默认开启文件缓存（`propertyFileCacheEnabled=true`），把远端配置写本地文件，启动/远程失败时读本地文件或 classpath 种子（SourceType REMOTE/LOCAL/CONFIGMAP/NONE），详见 A3：

```java
  public void onLongPollNotified(ServiceDTO longPollNotifiedServiceDto, ApolloNotificationMessages remoteMessages) {
    m_longPollServiceDto.set(longPollNotifiedServiceDto);
    m_remoteMessages.set(remoteMessages);
    m_executorService.submit(new Runnable() {
      @Override
      public void run() {
        m_configNeedForceRefresh.set(true);
        trySync();
      }
    });
  }
```

**Apollo 灰度**（A4）：`GrayReleaseRuleItemDTO.matches` = `appId` 忽略大小写相等，且 `(IP 列表包含客户端 IP 或 "*")` 或 `(Label 列表包含客户端 label 或 "*")`；三选一规则项、无百分比、无权重；分支发布/合并/回滚以父 Namespace + 子 Cluster/Namespace 实现，灰度 Release 仍绑定规则 `releaseId`：

```java
  public boolean matches(String clientAppId, String clientIp, String clientLabel) {
    return (appIdMatches(clientAppId) && ipMatches(clientIp))
        || (appIdMatches(clientAppId) && labelMatches(clientLabel));
  }

  private boolean appIdMatches(String clientAppId) {
    return this.clientAppId.equalsIgnoreCase(clientAppId);
  }

  private boolean ipMatches(String clientIp) {
    return this.clientIpList.contains(ALL_IP) || clientIpList.contains(clientIp);
  }

  private boolean labelMatches(String clientLabel) {
    return this.clientLabelList.contains(ALL_Label) || clientLabelList.contains(clientLabel);
  }
```

**Nacos 灰度**（N7）：内置 `BetaGrayRule`（`betaIps` 逗号列表，`labels` 里 `ClientIp` 精确匹配，priority `Integer.MAX_VALUE`）与 `TagGrayRule`（`tagValue` 精确匹配 labels 里的 `Vipserver-Tag`，priority `Integer.MAX_VALUE-1`）；Beta 优先于 Tag，匹配即返回该 gray 配置；没有 Apollo 的分支 Release/合并回滚/历史操作链，也不支持百分比/权重：

```java
    @Override
    protected void parse(String rawGrayRule) throws NacosException {
        Set<String> betaIps = new HashSet<>();
        String[] ips = rawGrayRule.split(",");
        for (String ip : ips) {
            betaIps.add(ip);
        }
        this.betaIps = betaIps;
    }
    
    @Override
    
    public boolean match(Map<String, String> labels) {
        return labels.containsKey(CLIENT_IP_LABEL) && betaIps.contains(labels.get(CLIENT_IP_LABEL));
    }
```

```java
    @Override
    protected void parse(String rawGrayRule) throws NacosException {
        if (StringUtils.isBlank(rawGrayRule)) {
            return;
        }
        this.tagValue = rawGrayRule;
    }
    
    @Override
    public boolean match(Map<String, String> labels) {
        return labels.containsKey(VIP_SERVER_TAG_LABEL) && tagValue.equals(labels.get(VIP_SERVER_TAG_LABEL));
    }
```

**对比结论**：Apollo 的灰度是"分支级配置 + 可发布/合并/回滚的治理流程"，适合需要多环境/多人审批/分支验证/一键回滚的团队，代价是 Namespace 分支、规则、历史维护成本；Nacos 的灰度是"同一配置的 Beta/Tag 独立内容 + 查询链优先级"，实现轻、直观、适合网关标签/IP 灰度，但没有分支级全量/增量合并/回滚对象，也不能在灰度期内对 gray 配置做独立发布历史合并（需要依赖外部流程/配置历史）。两者内置都没有百分比，百分比要么由网关/客户端按流量比例路由到不同 dataId/namespace，要么扩展 GrayRule/客户端分流。

---

## 五、权限、审计与开放能力：多级 RBAC+治理 vs 插件化 Auth

Apollo（A5）：`UnifiedPermissionValidator` 按 `UserIdentityContextHolder.authType` 路由到 `UserPermissionValidator`（Portal 用户，`UserRole`）或 `ConsumerPermissionValidator`（OpenAPI 消费者，`ConsumerRole`）；Consumer 的 `hasModifyNamespacePermission/hasReleaseNamespacePermission` 只要拥有该 app 的 `CreateNamespace` 就放行，`isSuperAdmin` 恒 false；权限=`PermissionType`（9 个）x `TargetId`（appId / appId+namespace(+env) / appId+env+cluster / SystemRole），修改/发布是 env 无关 namespace、单 env namespace、cluster 级三候选任一命中：

```java
  @Override
  public boolean hasModifyNamespacePermission(String appId, String env, String clusterName,
      String namespaceName) {
    if (hasCreateNamespacePermission(appId)) {
      return true;
    }
    return super.hasModifyNamespacePermission(appId, env, clusterName, namespaceName);
  }

  @Override
  public boolean hasReleaseNamespacePermission(String appId, String env, String clusterName,
      String namespaceName) {
    if (hasCreateNamespacePermission(appId)) {
      return true;
    }
    return super.hasReleaseNamespacePermission(appId, env, clusterName, namespaceName);
  }
```

Nacos（N7）：`AuthFilter` + `@Secured(resource, action)` + `AuthPluginService SPI`（默认 `NacosAuthPluginService`）进入 `AuthPluginService`/RBAC；`NacosRoleServiceImpl.hasPermission`：`ROLE_ADMIN` 全局通过；非全局管理员访问 `console/` 资源直接 false（console 特例）；其余遍历角色权限，`action.contains(permission.action)` 且资源通配符转正则匹配 `joinResource(resource)`；改密码入口特判放行。`AuthConfigs` 中 `nacos.core.auth.enabled` 默认 false，开启后还校验认证类型，集群模式要求 `server.identity.key/value` 非空：

```java
    public boolean hasPermission(NacosUser nacosUser, Permission permission) {
        if (isUpdatePasswordPermission(permission)) {
            return true;
        }
        
        List<RoleInfo> roleInfoList = getRoles(nacosUser.getUserName());
        if (CollectionUtils.isEmpty(roleInfoList)) {
            return false;
        }
        
        // Global admin pass:
        for (RoleInfo roleInfo : roleInfoList) {
            if (AuthConstants.GLOBAL_ADMIN_ROLE.equals(roleInfo.getRole())) {
                nacosUser.setGlobalAdmin(true);
                return true;
            }
        }
        
        // Old global admin can pass resource 'console/':
        if (permission.getResource().getName().startsWith(AuthConstants.CONSOLE_RESOURCE_NAME_PREFIX)) {
            return false;
        }
        
        // For other roles, use a pattern match to decide if pass or not.
        for (RoleInfo roleInfo : roleInfoList) {
            List<PermissionInfo> permissionInfoList = getPermissions(roleInfo.getRole());
            if (CollectionUtils.isEmpty(permissionInfoList)) {
                continue;
            }
            for (PermissionInfo permissionInfo : permissionInfoList) {
                String permissionResource = permissionInfo.getResource().replaceAll("\\*", ".*");
                String permissionAction = permissionInfo.getAction();
                if (permissionAction.contains(permission.getAction()) && Pattern.matches(permissionResource,
                        joinResource(permission.getResource()))) {
                    return true;
                }
            }
        }
        return false;
    }
```

```java
    /**
     * Whether auth enabled.
     */
    @Value("${" + Constants.Auth.NACOS_CORE_AUTH_ENABLED + ":false}")
    private boolean authEnabled;
    
    /**
     * Which auth system is in use.
     */
    @Value("${" + Constants.Auth.NACOS_CORE_AUTH_SYSTEM_TYPE + ":}")
    private String nacosAuthSystemType;
    
    @Value("${" + Constants.Auth.NACOS_CORE_AUTH_SERVER_IDENTITY_KEY + ":}")
    private String serverIdentityKey;
    
    @Value("${" + Constants.Auth.NACOS_CORE_AUTH_SERVER_IDENTITY_VALUE + ":}")
    private String serverIdentityValue;
    
    @Value("${" + Constants.Auth.NACOS_CORE_AUTH_ENABLE_USER_AGENT_AUTH_WHITE + ":false}")
    private boolean enableUserAgentAuthWhite;
```

**差异**：Apollo 把权限作用在"应用/环境/集群/Namespace + Portal 用户/OpenAPI 消费者"上，配合 `Admin` 审计（旧 `Audit` + 新 `AuditLog/DataInfluence` + `ConsumerAudit`）和 OpenAPI `/openapi/v1`（ConsumerToken、sha256 盐、过期、rateLimit、429、portal 会话复用）；Nacos 权限围绕"资源字符串 + 动作"（如 `console/namespaces`、配置/命名数据资源），认证拉起插件，默认关闭、开启需配置 identify key，没有 Apollo 的 PortalDB 用户/角色/应用多级表与 OpenAPI Consumer 角色体系；Nacos OpenAPI/HTTP 接口直接使用同套 Auth 插件（登录 token/账号）访问。迁移时不能把 Apollo 的 app/namespace 角色直接映射为 Nacos 角色：Nacos 资源是通配符字符串，动作是 READ/WRITE，且 console 资源受限；审计需求要用 Apollo 或外部平台补齐。

---

## 六、集群一致性、高可用与双机房：DB 事件+Eureka vs Distro/JRaft+DB

Apollo（A6）：配置数据在每环境 ConfigDB，Config Service 无状态+内嵌 Eureka/Meta，Admin 注册到同一 Eureka；Portal 每个环境通过 Meta 找 Admin，默认 JDBC Session 存 PortalDB；Config Service 启动后 `ApolloEurekaClientConfig` 翻转 `fetch-registry/register-with-eureka` 自注册；发布写 DB 后靠每实例 1s 扫描，集群没有 Raft/Paxos 共识，HA 依赖 DB 高可用和同城双机房共享同一 ConfigDB/PortalDB（无跨 DC 复制）：

```java
public class ApolloEurekaClientConfig extends EurekaClientConfigBean {

  private final BizConfig bizConfig;
  private final RefreshScope refreshScope;
  private static final String EUREKA_CLIENT_BEAN_NAME = "eurekaClient";

  public ApolloEurekaClientConfig(final BizConfig bizConfig, final RefreshScope refreshScope) {
    this.bizConfig = bizConfig;
    this.refreshScope = refreshScope;
  }

  /**
   * Assert only one zone: defaultZone, but multiple environments.
   */
  @Override
  public List<String> getEurekaServerServiceUrls(String myZone) {
    List<String> urls = bizConfig.eurekaServiceUrls();
    return CollectionUtils.isEmpty(urls) ? super.getEurekaServerServiceUrls(myZone) : urls;
  }

  @EventListener
  public void listenApplicationReadyEvent(ApplicationReadyEvent event) {
    this.refreshEurekaClient();
  }

  private void refreshEurekaClient() {
    if (!super.isFetchRegistry()) {
      super.setFetchRegistry(true);
      super.setRegisterWithEureka(true);
      refreshScope.refresh(EUREKA_CLIENT_BEAN_NAME);
    }
  }
```

Nacos 2.5.5 的一致性分层（N4/N5/N6）：临时实例/客户端走 **Distro AP**，`DistroProtocol.sync` 对每个 other member 以延迟任务投递 `DistroDelayTask`（默认 sync delay 1s、延迟引擎 100ms；verify 5s/失败 3s）；持久实例与 service/instance metadata 走 **JRaft CP**，`JRaftProtocol.write` 调 `writeAsync` 并最多等 10s，`raftServer.commit` 走组内多数派；配置默认 **外置 DB + 各节点 dump/通知**，配置一致性不是 JRaft，只有显式 `embeddedStorage` 时才有 `nacos_config` Raft 组、`EmbeddedDumpService` 仅 leader dump（N6）：

```java
    public void sync(DistroKey distroKey, DataOperation action) {
        sync(distroKey, action, DistroConfig.getInstance().getSyncDelayMillis());
    }
    
    /**
     * Start to sync data to all remote server.
     *
     * @param distroKey distro key of sync data
     * @param action    the action of data operation
     * @param delay     delay time for sync
     */
    public void sync(DistroKey distroKey, DataOperation action, long delay) {
        for (Member each : memberManager.allMembersWithoutSelf()) {
            syncToTarget(distroKey, action, each.getAddress(), delay);
        }
    }
    
    /**
     * Start to sync to target server.
     *
     * @param distroKey    distro key of sync data
     * @param action       the action of data operation
     * @param targetServer target server
     * @param delay        delay time for sync
     */
    public void syncToTarget(DistroKey distroKey, DataOperation action, String targetServer, long delay) {
        DistroKey distroKeyWithTarget = new DistroKey(distroKey.getResourceKey(), distroKey.getResourceType(),
                targetServer);
        DistroDelayTask distroDelayTask = new DistroDelayTask(distroKeyWithTarget, action, delay);
        distroTaskEngineHolder.getDelayTaskExecuteEngine().addTask(distroKeyWithTarget, distroDelayTask);
        if (Loggers.DISTRO.isDebugEnabled()) {
            Loggers.DISTRO.debug("[DISTRO-SCHEDULE] {} to {}", distroKey, targetServer);
        }
    }
```

```java
    @Override
    public CompletableFuture<Response> aGetData(ReadRequest request) {
        return raftServer.get(request);
    }
    
    @Override
    public Response write(WriteRequest request) throws Exception {
        CompletableFuture<Response> future = writeAsync(request);
        // Here you wait for 10 seconds, as long as possible, for the request to complete
        return future.get(10_000L, TimeUnit.MILLISECONDS);
    }
    
    @Override
    public CompletableFuture<Response> writeAsync(WriteRequest request) {
        return raftServer.commit(request.getGroup(), request, new CompletableFuture<>());
    }
```

**HA 对照**：Apollo 的高可用由"Config Service 多实例+Eureka 自注册+Admin 多实例+Portal JDBC Session 共享+ConfigDB/PortalDB 高可用"组成，Portal 进程相对独立、读写路径分离；Nacos 是单一 Server 集群（命名+配置共用进程与端口），集群规模一般奇数（Raft/成员管理），依赖低延迟内网，Distro/Raft 由应用内协议负责，配置外置 DB 默认靠 DB 高可用；Nacos 没有独立 PortalDB/Admin 进程，但多了 Distro AP/JRaft CP/gRPC 长连接/本地 dump 磁盘配额等运维维度。两者都不提供跨机房配置 DB 复制/多活冲突解决：Apollo 同城双机房是共享 ConfigDB/PortalDB，Nacos 多机房/异地部署也需外部 DB 复制与客户端就近接入/独立环境，不能把 Raft 当成跨机房多活方案。

---

## 七、选型与迁移：什么时候选谁

### 7.1 选型矩阵

| 场景 | 更倾向 | 理由 |
|---|---|---|
| 需要强发布治理：配置审核流程、Release 历史、一键回滚、灰度分支合并、应用/环境/namespace RBAC、单独审计、OpenAPI 给多团队用 | Apollo | A1/A4/A5：Release 快照、灰度分支/合并/回滚、多级权限、审计三套、ConsumerToken；代价是组件多、运维重 |
| 已有微服务体系需要注册发现 + 配置中心一体，偏好 gRPC 长连接、Distro AP/JRaft CP、轻量集群部署 | Nacos | N2/N4/N5/N6/N8：一套 Server 同时承载命名与配置，临时实例 Distro，持久实例 Raft，配置 gRPC 推送+HTTP 长轮询回退，AuthPlugin 可插拔 |
| 需要内置灰度按 IP/Tag 切流、无分支合并诉求 | Nacos 更轻；需要分支发布/合并回滚则 Apollo | Apollo 灰度是父子分支+规则；Nacos 是 Beta/Tag 独立 gray 配置；两者都不原生支持百分比 |
| 多环境强隔离、Portal 统一管理多环境、每环境独立 DB | Apollo 模型更直接 | 每环境 ConfigDB/Config/Admin + Portal 配置 envs/meta；Nacos 用 namespace/group 逻辑隔离，物理 DB 默认一套（也可多实例/多集群） |
| 运维人力有限，想少维护进程和 PortalDB；已有云原生/阿里生态 | Nacos | 一个 Server 集群 + 一个 DB（默认）/embedded storage；gRPC 9848/9849；AuthPlugin；Apollo 还要 Portal/Admin/Config/Eureka/JDBC Session/OpenAPI |
| 极简只做配置中心，不要注册中心；大量非 Java/多语言客户端、需要 OpenAPI 发布 | Apollo | OpenAPI + ConsumerToken + 发布/回滚/灰度 API 完整；Nacos 也支持 HTTP API 但消费者/角色/审计治理弱于 Apollo Portal |
| 跨机房强一致/多活配置 | 两者都不直接给；需 DB+外部多活/独立环境 | Apollo 同城双机房共享 DB；Nacos 配置默认 DB+dump，Raft 不覆盖跨机房多活；独立环境与外部发布更可控 |

### 7.2 迁移路线（Apollo ↔ Nacos）

1. **盘点与映射**：Apollo `env/cluster/namespace/item` → Nacos `namespace(tenant)/group/dataId/content`；Apollo Namespace 是 properties/yaml 等多 key 文件，Nacos 一份 content 建议一个 dataId（保持原格式，避免拆成大量单 key）；Apollo 的 `application`/公共/私有/关联 Namespace 要决定 Nacos namespace/group 边界；Apollo Cluster 不要误映射成 Nacos 命名 Cluster（Nacos cluster 属服务发现），可作为 group 或 namespace 维度。
2. **保留发布语义的替代**：Apollo ReleaseKey/ReleaseHistory/回滚在 Nacos 没有等价发布对象；用 CI/CD 记录版本、配置历史/审计、发布流水线替代；Apollo 灰度分支的"建分支→改→发布→合并/回滚"映射为 Nacos 的 Beta/Tag gray 配置 + 外部审批/验证/清理流程；两者都无百分比，百分比灰需网关/客户端分流。
3. **双发/双订阅**：新配置先写 Apollo，再由发布器调 Nacos OpenAPI 发布（或反向）；客户端迁移期间双订阅/影子读，比较两边解析后配置差异；灰度按服务/实例标签切流（N8 方法论）；回滚保留旧 SDK 与旧配置路径。
4. **权限/审计/OpenAPI 重建**：Apollo 的 RBAC（应用/环境/namespace/集群、ConsumerRole、OpenAPI ConsumerToken）无法直接导入 Nacos RBAC（资源通配符+读写动作+console 特例）；重新设计 Nacos 角色/权限/认证插件（开启 auth、identity key/value、登录/token），审计走外部日志/平台；如果依赖 Apollo OpenAPI 给第三方系统调用，Nacos 侧需重建 API 网关鉴权/发布接口/限流。
5. **客户端与 SDK**：Apollo Spring `@Value`/`ConfigService`/`@ApolloConfigChangeListener`、本地磁盘缓存/classpath 种子、`SourceType` 语义与 Nacos `@RefreshScope`/`NacosConfigManager`/gRPC 订阅/HTTP 回退不同；重新验证占位符、YAML/Properties 解析、刷新时机、启动期失败兜底；Nacos 命名发现 SDK 与 Apollo 无关。
6. **HA/网络/运维**：Nacos 准备奇数节点集群、gRPC 9848/9849/LB、DB（或 embedded storage 及 `nacos_config` Raft）、磁盘空间/配额（盘满 FATAL）、Auth 配置；Apollo 侧保留 ConfigDB/PortalDB、Eureka/Meta、Admin/Portal 网络隔离；迁移窗口验证长连接数/DB 连接/发布延迟/灰度命中/回滚。
7. **回滚**：保留旧 Apollo 环境与客户端配置开关，按服务灰度切回；双写阶段注意两边差异不要反向污染；停止双写前确认旧审计/报表/OpenAPI 调用方全部迁移。

### 7.3 面试速答与常问对比

| 问题 | 回答要点 |
|---|---|
| Apollo 和 Nacos 配置推送机制区别？ | Apollo：写 DB Release+ReleaseMessage；每 Config Service 1s 扫表；HTTP 长轮询 DeferredResult；客户端带 releaseKey 拉 /configs（304/可选增量）。Nacos 2.x：写 DB+事件；节点 dump 本地盘+JVM ConfigCache；gRPC 订阅 ConfigChangeBatchListenRequest + RpcConfigChangeNotifier 推 ConfigChangeNotifyRequest；HTTP LongPollingService 兼容/回退；UDP 是 1.x 命名旧机制。 |
| 谁的配置一致性更强？ | 都是最终一致；Apollo 以 Release 快照和 DB 事件扫描为中心，Nacos 以每节点 dump/缓存+gRPC 通知为中心；Nacos 的 Raft 主要覆盖持久实例/元数据（及显式 embeddedStorage 的 config），默认外置 DB 配置不靠 Raft。 |
| 灰度哪个强？ | Apollo 强在分支发布/合并/回滚/历史，规则 appId+IP/Label（无百分比）；Nacos 强在轻量 Beta(IP)/Tag(Vipserver-Tag) 查询链（无百分比、无分支合并回滚）；两者百分比都要网关/客户端/扩展。 |
| 权限模型如何对比？ | Apollo：9 PermissionType 多级 target + UserRole/ConsumerRole + superAdmin 配置 + Audit/OpenAPI ConsumerToken；Nacos：AuthPlugin SPI + RBAC（ROLE_ADMIN、console/ 特例、资源通配+动作），auth 默认关闭，开启需 identity key；无 1:1 映射。 |
| HA 怎么部署？ | Apollo：每环境 Config/Admin 多实例+内嵌 Eureka/Meta+ConfigDB；Portal 多实例+PortalDB/JDBC Session；同城双机房共享 DB。Nacos：奇数 Server 集群+DB（或 embedded storage）+gRPC 端口；Distro AP、JRaft CP；无内建跨机房复制。 |
| 迁移最大坑？ | Release 快照/灰度分支/RBAC/审计/OpenAPI 无等价物；Namespace/Cluster/Namespace 到 namespace/group/dataId 映射改变发布原子性；AuthPlugin 与权限模型重建；双发/双订阅/灰度切流与回滚；Nacos 服务端 dump 磁盘与 gRPC 连接数运维。 |
| 为什么不选其中一个“全能”？ | Apollo 专注配置治理，不含业务服务发现；Nacos 注册+配置一体但权限/审计/OpenAPI 治理模型较薄；选择取决于治理需求、团队运维与生态，不是性能单点。 |

---

## 八、写在最后：Apollo 7 篇收官

Apollo 7 篇从 `Namespace/Item/Release` 模型（A1）、`ReleaseMessageScanner`+HTTP 长轮询+客户端本地文件缓存（A2/A3）、灰度分支/合并/回滚（A4）、多级 RBAC/三套审计/OpenAPI ConsumerToken（A5）、Config/Admin/Portal+Eureka/Meta+共享 DB 双机房（A6），走到与 Nacos 2.5.5 的横向对比（A7）。一句话记住差异：**Apollo 用"不可变 Release 快照 + DB 事件扫描 + 治理面"解决"配置如何被安全发布和追溯"；Nacos 用"ConfigInfo/灰度表 + 每节点 dump 缓存 + gRPC 推送/订阅 + Distro/JRaft"解决"注册与配置如何在微服务集群中轻量、统一地分发"**。两者都没有百分比灰度、都没有跨机房配置多活，也都不是"推送就强一致"；选型和迁移都要回到发布语义、灰度流程、权限审计、HA/DB 依赖和客户端容错逐项落地。

Apollo 系列至此 7/7 完结；接下来生成 `apollo/00-索引.*`，同步 README、全局索引与 `00-系列总纲.md`，再按总纲进入 **Dubbo 10 篇**。

> **本文校验**：Apollo 服务端 2.5.3（tag `v2.5.3`，commit `6ca3882a39b865b62415158eeac990629f61beb8`）+ apollo-java 2.5.0（tag `v2.5.0`，commit `04176ca6ad2a114ea9da0ef64a7535ae2f27a93d`）；Nacos 2.5.5（tag `2.5.5`，commit `e3c8420a30f59286cb282856320f58785bb87591`）；代码片段来自双方源码节选，依据包括 Apollo `Release`、`ReleaseMessageScanner`、`NotificationControllerV2`、`RemoteConfigRepository`、`GrayReleaseRuleItemDTO`、`ConsumerPermissionValidator`、`ApolloEurekaClientConfig` 等，以及 Nacos `ConfigInfo`、`ConfigOperationService`、`DumpProcessor`、`ConfigCacheService`、`ConfigChangeBatchListenRequestHandler`、`RpcConfigChangeNotifier`、`BetaGrayRule`、`TagGrayRule`、`NacosRoleServiceImpl`、`AuthConfigs`、`DistroProtocol`、`JRaftProtocol` 等；并对照本仓库 Nacos N1–N8 已核对结论。
