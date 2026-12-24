#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 D7 内容配图（手机版）：Dubbo 协议与编解码。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, PURPLE, TEAL, card, header, render,  # noqa: E402
                        section, step, svg)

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


if __name__ == "__main__":
    svg_path = Path("/tmp/dubbo-d7-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-wire-protocol.png", FIG_DIR / "web" / "fig1-wire-protocol.jpg")
