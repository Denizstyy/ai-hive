"""The AI sites that the connector knows: address, colour on dark, and name after @."""

SITES = {
    "ChatGPT": ("https://chatgpt.com/", "#5fe0b2", "chatgpt"),
    "Claude": ("https://claude.ai/new", "#f0a581", "claude"),
    "Gemini": ("https://gemini.google.com/app", "#93b7ff", "gemini"),
    "Perplexity": ("https://www.perplexity.ai/", "#64d5e2", "perplexity"),
    "DeepSeek": ("https://chat.deepseek.com/", "#7f95ff", "deepseek"),
    "Grok": ("https://grok.com/", "#d9dbe8", "grok"),
    "Copilot": ("https://copilot.microsoft.com/", "#f295d3", "copilot"),
    "Mistral": ("https://chat.mistral.ai/chat", "#ff9157", "mistral"),
    "Qwen": ("https://chat.qwen.ai/", "#b59bff", "qwen"),
    "Kimi": ("https://www.kimi.com/", "#6bcbff", "kimi"),
    "Z.ai": ("https://chat.z.ai/", "#bfe572", "zai"),
    "Meta AI": ("https://www.meta.ai/", "#62a8ff", "meta"),
}
MENTIONS = {mention: site for site, (_, _, mention) in SITES.items()}
