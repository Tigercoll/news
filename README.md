# News Digest

一个独立的新闻汇总脚本项目。

它会同时调用 Tavily 和 Exa，抓取以下四类热点新闻：

- 国际热点新闻
- 国内热点新闻
- AI 热点新闻
- 科技热点新闻

每个栏目最多保留 5 条结果，做基础去重后输出为一个 Markdown 文件，并默认覆盖 `daily_news.md`。

## 功能

- 同时检索 Tavily 和 Exa
- 标题与 URL 去重
- 规则化中文摘要
- 固定 Markdown 模板输出
- 预留 `LLMSummarizer` 扩展点，后续可自行接入大模型

## 项目结构

```text
news/
├── __init__.py
├── news_digest.py
├── test_news_digest.py
└── README.md
```

## 环境要求

- Python 3.10+
- 可访问 Tavily 和 Exa API

## 环境变量

运行前设置：

```bash
export TAVILY_API_KEY="your_tavily_api_key"
export EXA_API_KEY="your_exa_api_key"
```

## 使用方法

在 `/home/tigercoll/projects` 目录下运行：

```bash
python3 -m news.news_digest --output /home/tigercoll/projects/news/daily_news.md
```

可选参数：

```bash
python3 -m news.news_digest --help
```

- `--output`：输出 Markdown 文件路径，默认 `daily_news.md`
- `--days`：检索时间窗口，默认 `2`

示例：

```bash
python3 -m news.news_digest \
  --output /home/tigercoll/projects/news/daily_news.md \
  --days 2
```

## 测试

在 `/home/tigercoll/projects` 目录下运行：

```bash
python3 -m unittest news.test_news_digest -v
```

## 输出格式

生成的 Markdown 文件包含：

- 生成时间
- 数据源
- 摘要方式
- 四个固定栏目
- 每条新闻的标题、来源、链接、中文摘要

## 后续接入大模型

当前默认摘要器为 `RuleBasedSummarizer`。

如果后续你要接入自己的模型，可以在 [`news_digest.py`](/home/tigercoll/projects/news/news_digest.py) 中补充 `LLMSummarizer` 的实现，然后在 `generate_digest()` 中替换默认摘要器。
