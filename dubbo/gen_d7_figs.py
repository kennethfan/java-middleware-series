#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D7 内容配图（手机版）：Dubbo 协议与编解码。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, footer_box, header,  # noqa: E402
                        render, rows_card, section, step, svg)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-协议与编解码-figs"
DUBBO = "#1d4ed8"


def fig1():
    b, y = header("图 1 · Dubbo 线协议：16B 头到 Decodeable", "Header · Codec2 · DubboCodec",
                  ["Dubbo 3.3.8 · 帧长 = 16 + bodyLength（大端）",
                   "半包 NEED_MORE_INPUT；粘包 MultiMessage；心跳 event+null"])
    y = section(b, y, "① 16 字节头", DUBBO)
    y = step(b, y, "magic", "2B 0xdabb；非 magic→Telnet 回退", DUBBO)
    y = step(b, y, "flag", "req 0x80｜twoWay 0x40｜event 0x20｜ser 5bit", DUBBO)
    y = step(b, y, "status/id/len", "status 1B（响应）；id 8B；len 4B，大端", DUBBO)
    y = step(b, y, "总长", "16+len；len 不含 header；无分隔符", DUBBO)
    y = step(b, y, "心跳", "HEARTBEAT_EVENT=null；event + null 字节", DUBBO)
    y = step(b, y, "限制", "serId≤31；payload 默认 8MB；status=20 OK", DUBBO, arrow_next=False)

    y = section(b, y, "② 拆包/粘包", TEAL)
    y = step(b, y, "ExchangeCodec", "readable<16 或 <16+len→NEED_MORE_INPUT", TEAL)
    y = step(b, y, "限长流", "ChannelBufferInputStream(len)；skipUnused", TEAL)
    y = step(b, y, "超长响应", "finishRespWhenOverPayload→合成 CLIENT_ERROR", TEAL)
    y = step(b, y, "Netty", "ByteToMessageDecoder：保存/复位 readerIndex", TEAL)
    y = step(b, y, "多帧", "DubboCountCodec→MultiMessage；_input/_output", TEAL)
    y = step(b, y, "编排", "HeaderExchanger→DecodeHandler→HeaderExchange", TEAL, arrow_next=False)

    y = section(b, y, "③ DubboCodec 体", AMBER)
    y = step(b, y, "请求体", "version/service/ver/method/desc/args/attachments", AMBER)
    y = step(b, y, "响应体", "flag 0..5（异常/值/空×附件）；Version 定附件", AMBER)
    y = step(b, y, "序列化", "URL 或 invocation 的 ID；心跳用 proto", AMBER)
    y = step(b, y, "状态", "OK=20；非 OK body=UTF errorMessage", AMBER)
    y = step(b, y, "失败", "请求 broken→BAD_REQUEST；响应 CLIENT_ERROR", AMBER)
    y = step(b, y, "错误回执", "编码超限→BAD_RESPONSE / SER_ERROR", AMBER, arrow_next=False)

    y = section(b, y, "④ Decodeable 与 Netty", PURPLE)
    y = step(b, y, "线程", "decode.in.io.thread 默认 false；隔离强制 true", PURPLE)
    y = step(b, y, "DecodeHandler", "received 调 decode()；hasDecoded 防重", PURPLE)
    y = step(b, y, "安全", "PermittedSerializationKeeper；异常回错误", PURPLE)
    y = step(b, y, "类型", "ServiceRepository 查参数类型；TCCL 切换", PURPLE)
    y = step(b, y, "Netty 管道", "TLS→decoder→encoder→Idle→handler", PURPLE)
    y = step(b, y, "心跳", "client idle→HeartBeatRequest；server idle close；60s", PURPLE)
    y = step(b, y, "校验", "心跳响应按 HeartBeatResponse.proto", PURPLE, arrow_next=False)

    y = section(b, y, "⑤ 默认值/易错点", DUBBO)
    y = card(b, y, [
        "HEADER=16；magic=0xdabb；payload=8MB",
        "serId≤31；半包复位；粘包 MultiMessage",
        "DecodeHandler 包装；HEARTBEAT_EVENT=null",
        "心跳=event+null 字节；响应 flag 0..5",
        "附件看 Version 支持；decode.in.io.thread 默认 false",
        "隔离模式强制 true；下一步 D8：Hessian2",
    ], color=DUBBO)
    return svg(y + 20, b)


def fig2():
    """一帧的生命周期：编码、分片、解码、回执。"""
    b, y = header("图 2 · 一帧 Dubbo 报文的端到端流程", "编码 → 分片 → 判帧 → 解码 → 回执",
                  ["输入：请求/响应对象；输出：解码后的 Request/Response",
                   "关键点：长度回填、NEED_MORE_INPUT 复位、Decodeable 延迟"])
    y = section(b, y, "① 发送端编码", DUBBO)
    y = step(b, y, "encodeRequest", "选序列化器；写 magic/flag/id", DUBBO)
    y = step(b, y, "预留 16B", "writerIndex 先跳过 header 写 body", DUBBO)
    y = step(b, y, "回填 length", "body 写完后把 len 写入 header[12..15]", DUBBO)
    y = step(b, y, "失败兜底", "清掉半截帧；发 BAD_RESPONSE 或 SERIALIZATION_ERROR", DUBBO)

    y = section(b, y, "② 网络与拆包", TEAL)
    y = step(b, y, "TCP 分片", "任意读到的字节数；由累积缓冲拼接", TEAL)
    y = step(b, y, "ByteToMessageDecoder", "保存 readerIndex，逐轮调 codec.decode", TEAL)
    y = step(b, y, "header 不足", "readable<16 → NEED_MORE_INPUT，复位", TEAL)
    y = step(b, y, "body 不足", "readable<16+len → NEED_MORE_INPUT，复位", TEAL)
    y = step(b, y, "帧完整", "ChannelBufferInputStream(len) + decodeBody", TEAL)
    y = step(b, y, "多帧", "DubboCountCodec 循环 → 单对象或 MultiMessage", TEAL, arrow_next=False)

    y = section(b, y, "③ 解码与结果", AMBER)
    y = step(b, y, "decodeBody", "请求/响应、事件/心跳、OK/非OK 分派", AMBER)
    y = step(b, y, "请求体", "version/service/ver/method/desc/args/att", AMBER)
    y = step(b, y, "响应体", "flag 0..5 读值/异常/附件；非 OK 读 UTF", AMBER)
    y = step(b, y, "Decodeable", "默认只读 body 字节，构造未解码对象", AMBER)
    y = step(b, y, "DecodeHandler", "后续链路触发 decode()；hasDecoded 防重", AMBER, arrow_next=False)

    y = section(b, y, "④ 返回与心跳", PURPLE)
    y = step(b, y, "Response", "状态+result；DefaultFuture 完成", PURPLE)
    y = step(b, y, "心跳", "event 位 + 该序列化器的 null 字节", PURPLE)
    y = step(b, y, "空闲", "client 读空闲发心跳；server 空闲关连接", PURPLE, arrow_next=False)

    y = footer_box(b, y + 4, [
        "帧边界只靠 16B 头里的 length；没有分隔符，也不依赖换行；",
        "半包留在 Netty cumulation，粘包由 DubboCountCodec 拆 MultiMessage。",
    ], color=TEAL)
    return svg(y + 20, b)


def fig3():
    """解码状态迁移与失败回执映射。"""
    b, y = header("图 3 · 解码状态与失败回执", "从收到字节到 hasDecoded 的状态线",
                  ["半包是状态，不是错误；NEED_MORE_INPUT 必须复位 readerIndex",
                   "请求坏帧回 BAD_REQUEST，响应错误回 CLIENT_ERROR"])
    y = section(b, y, "① 一帧的状态迁移", DUBBO)
    y = step(b, y, "HEADER_INCOMPLETE", "readable<16 → NEED_MORE_INPUT，复位到帧起点", DUBBO)
    y = step(b, y, "HEADER_READY", "magic/flag/len 可读；校验响应是否超 payload", DUBBO)
    y = step(b, y, "BODY_INCOMPLETE", "readable<16+len → NEED_MORE_INPUT，复位", DUBBO)
    y = step(b, y, "FRAME_READY", "按 len 限长读 body，decodeBody", DUBBO)
    y = step(b, y, "DECODEABLE", "默认只建 Decodeable；hasDecoded=false", DUBBO)
    y = step(b, y, "DECODED", "DecodeHandler 调 decode()；hasDecoded=true", DUBBO, arrow_next=False)

    y = section(b, y, "② 失败回执映射", AMBER)
    y = rows_card(b, y, [
        ("请求解码失败", "setBroken(true) → HeaderExchangeHandler 回 BAD_REQUEST"),
        ("响应解码失败", "status=CLIENT_ERROR + errorMessage；future 失败醒来"),
        ("响应头 len 超 payload", "解码端直接合成 CLIENT_ERROR，不读 body"),
        ("响应编码失败", "清半截帧，尝试 BAD_RESPONSE；超限用 SERIALIZATION_ERROR"),
        ("重复 decode", "hasDecoded 为 true 直接返回；失败后也置 true，不重试"),
        ("心跳帧", "event 位 + null 字节；响应按 proto 选序列化器"),
    ], color=AMBER, row_h=46)

    y = section(b, y, "③ 线程与安全边界", TEAL)
    y = step(b, y, "decode.in.io.thread", "默认 false；隔离模式强制 true", TEAL)
    y = step(b, y, "序列化白名单", "PERMITTED_SERIALIZATION 校验 keyWithoutGroup", TEAL)
    y = step(b, y, "TCCL 与类型", "drawPts 查 ProviderModel，切 TCCL 后还原", TEAL, arrow_next=False)

    y = footer_box(b, y + 4, [
        "排障先确认状态：半包复位是否正确、hasDecoded 是否提前置位；",
        "再看回执：请求坏帧与响应失败是两种状态码。",
    ], color=TEAL)
    return svg(y + 20, b)


if __name__ == "__main__":
    fig1_path = Path("/tmp/dubbo-d7-mobile.svg")
    fig1_path.write_text(fig1(), encoding="utf-8")
    render(fig1_path, FIG_DIR / "fig1-wire-protocol.png", FIG_DIR / "web" / "fig1-wire-protocol.jpg")

    fig2_path = Path("/tmp/dubbo-d7-fig2.svg")
    fig2_path.write_text(fig2(), encoding="utf-8")
    render(fig2_path, FIG_DIR / "fig2-frame-lifecycle.png", FIG_DIR / "web" / "fig2-frame-lifecycle.jpg")

    fig3_path = Path("/tmp/dubbo-d7-fig3.svg")
    fig3_path.write_text(fig3(), encoding="utf-8")
    render(fig3_path, FIG_DIR / "fig3-decode-state-failures.png", FIG_DIR / "web" / "fig3-decode-state-failures.jpg")
