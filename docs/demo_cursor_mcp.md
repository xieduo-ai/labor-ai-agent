# Cursor 调 MCP Server 现场演示脚本

> 答辩用：评委问「你的 MCP Server 真的能被外部 Agent 接入吗？」时，现场打开 Cursor 演示。

## 一、演示前准备（提前 5 分钟）

### 1. 启动 MCP Server
```bash
# 终端 1：启动 MCP Server（stdio 模式）
cd e:\projects\labor-ai-agent
$env:PYTHONPATH="."
E:\Anaconda\envs\laborai\python.exe mcp_server.py
```

### 2. 确认 Cursor 已配置 MCP
打开 Cursor → Settings → MCP Servers → 确认 `labor-ai` 已配置：
```json
{
  "mcpServers": {
    "labor-ai": {
      "command": "E:\\Anaconda\\envs\\laborai\\python.exe",
      "args": ["mcp_server.py"],
      "cwd": "e:\\projects\\labor-ai-agent"
    }
  }
}
```

## 二、现场演示脚本（3 分钟）

### Step 1：展示 MCP Server 已连接（30 秒）

**操作**：
```
在 Cursor 的 Chat 窗口，输入：
"列出你现在能调用的所有工具"
```

**预期输出**：
```
我可以调用以下 8 个工具：

1. calc_compensation — 计算经济补偿/赔偿金
2. search_law — 检索法条
3. analyze_case — 分析劳动案件
4. draft_document — 生成文书
5. list_cases — 列出所有案件
6. get_case — 获取案件详情
7. create_case — 创建案件
8. update_case — 更新案件
```

**答辩话术**：
> 「评委请看，Cursor 作为外部 AI Agent，已经识别出我们的 8 个 MCP 工具。这说明我们的服务不是封闭系统，任何支持 MCP 协议的 Agent 都能接入。」

---

### Step 2：现场调用 `calc_compensation`（1 分钟）

**操作**：
```
在 Cursor 的 Chat 窗口，输入：
"我月薪 8000，干了 3 年，被公司无理由辞退，帮我算算能拿多少赔偿"
```

**预期输出**：
```
[Cursor 自动调用 calc_compensation 工具]

工具参数：
- monthly_wage: 8000
- years_worked: 3
- termination_type: illegal_dismissal

工具返回：
{
  "economic_compensation": 24000,
  "damages": 48000,
  "total": 72000,
  "formula": "2N = 3 × 8000 × 2"
}

[Cursor 基于工具结果生成回答]
根据《劳动合同法》第 87 条，公司违法解除劳动合同，应支付二倍经济补偿：
- 经济补偿（N）：3 × 8000 = 24,000 元
- 违法解除赔偿金（2N）：3 × 8000 × 2 = 48,000 元
- 合计：72,000 元

这个金额来自确定性计算引擎，不是模型心算。
```

**答辩话术**：
> 「评委请看，Cursor 没有自己算这个数字——它调用了我们的 `calc_compensation` 工具，拿到确定性结果后才生成回答。这就是 MCP 的价值：外部 Agent 用我们的法律计算引擎，而不是自己心算。」

---

### Step 3：对比「纯模型心算」vs「调 MCP 工具」（1 分钟）

**操作**：
```
在 Cursor 的 Chat 窗口，输入：
"不用调用工具，你自己心算一下：月薪 6000，干了 3 年，没签劳动合同，能拿多少二倍工资？"
```

**预期输出（纯模型心算，会出错）**：
```
[Cursor 没有调用工具，直接心算]

二倍工资 = 3 × 6000 × 2 = 36,000 元
```

**答辩话术**：
> 「评委请看，Cursor 心算二倍工资，算成 36,000——错了！二倍工资有 11 个月封顶，正确答案应该是 11 × 6000 = 66,000。这就是为什么我们要做 MCP Server：不让模型心算，让它调我们的确定性引擎。」

**再输入**：
```
"现在调用 calc_compensation 工具重新算"
```

**预期输出（调工具，正确）**：
```
[Cursor 调用 calc_compensation]

工具参数：
- monthly_wage: 6000
- years_worked: 3
- claim_type: double_wage

工具返回：
{
  "double_wage": 66000,
  "formula": "11 × 6000（封顶 11 个月）"
}

二倍工资 = 66,000 元（11 个月封顶）
```

---

### Step 4：展示 `search_law` 工具（30 秒）

**操作**：
```
在 Cursor 的 Chat 窗口，输入：
"帮我检索一下《劳动合同法》第 82 条的原文"
```

**预期输出**：
```
[Cursor 调用 search_law 工具]

工具参数：
- law_name: "中华人民共和国劳动合同法"
- article_no: "第八十二条"

工具返回：
{
  "text": "用人单位自用工之日起超过一个月不满一年未与劳动者订立书面劳动合同的，应当向劳动者每月支付二倍的工资。用人单位违反本法规定不与劳动者订立无固定期限劳动合同的，自应当订立无固定期限劳动合同之日起向劳动者每月支付二倍的工资。"
}
```

**答辩话术**：
> 「评委请看，Cursor 没有凭记忆背法条——它调用了我们的 `search_law` 工具，从闭集 678 条法规里精确检索原文。这就是我们说的『法条不交给模型背』。」

## 三、常见问题预案

**Q：为什么不用 GPT-4o 直接算？**
> A：因为 GPT-4o 心算二倍工资会错成 36,000（应该是 66,000）。我们的 MCP Server 就是为了让外部 Agent 用确定性引擎，而不是自己心算。

**Q：Cursor 调你的工具，会不会泄露我的法律数据？**
> A：不会。我们的 MCP Server 是本地 stdio 模式，数据不出你的电脑。Cursor 只是调用工具，结果直接返回给你。

**Q：除了 Cursor，还能接什么 Agent？**
> A：任何支持 MCP 协议的 Agent 都能接——Claude Desktop、Windsurf、Cline、Continue 等。我们的 8 个工具是标准协议，不是私有接口。

## 四、录屏建议

如果答辩现场无法联网演示，提前录屏 3 分钟：
1. 录 Cursor Chat 窗口，从「列出工具」开始
2. 录 `calc_compensation` 调用过程（参数 + 返回值）
3. 录纯模型心算 vs 调工具的对比
4. 录 `search_law` 检索法条原文

录屏文件保存到 `docs/demo_cursor_mcp.mp4`，答辩时播放。
