# AI-agent and bot blocking: vendor survey

Read 2026-12-20 with plain `curl` on public pages. "Quote only" means no price is published. Unread pages are listed last and nothing is claimed about them.

## Vendors
| Vendor | Sells against AI agents | Published price and unit | Source |
|---|---|---|---|
| Cloudflare | Bot Management (Enterprise add-on, bot score 1-99 per request), AI Crawl Control on all plans (allow or block per crawler; pay-per-crawl in private beta), Web Bot Auth and verified agents, "Transact" bot behaviour class | Web plans Pro $20/mo billed annually, Business $200/mo billed annually; Bot Management Enterprise: quote only (contract) | https://www.cloudflare.com/plans/ ; https://developers.cloudflare.com/bots/get-started/bot-management/ ; https://developers.cloudflare.com/ai-crawl-control/ ; https://developers.cloudflare.com/bots/concepts/bot/signed-agents/ |
| DataDome | "Agentic Trust": identifies AI agents (Web Bot Auth, IP lists, reverse DNS, fingerprinting), intent detection (scraping, scalping, payment fraud), per-agent policies, monetization partners; built on Bot Protect | Quote only (pricing page returned 403, unread) | https://docs.datadome.co/docs/agentic-trust-getting-started.md ; https://docs.datadome.co/docs/ai-agent-identification.md |
| HUMAN Security | Bot Defender plus "AgenticTrust" to see and set permissions for AI agents; enabled by contacting HUMAN | Billed per requests per month; amount quote only | https://docs.humansecurity.com/applications-and-accounts/docs/getting-started-with-agentictrust.md ; https://docs.humansecurity.com/applications/application-protection-pricing.md |

Common pattern: sites let known, cryptographically identified agents through and block or charge the rest. Anthropic publishes how its hosted browsers identify themselves (a `Claude-Agent` User-Agent token plus published IP ranges): https://support.claude.com/en/articles/18234133-how-do-anthropic-hosted-browsers-identify-themselves-when-they-browse-the-web-on-a-user-s-behalf

## What is publicly known about Amazon
- Known: https://www.amazon.com/robots.txt (read 2026-12-20) has `Disallow: /` for Claude-User, ClaudeBot, Claude-Web, ChatGPT-User, GPTBot, PerplexityBot, GoogleAgent-Mariner, GoogleAgent-Shopping, Manus-User and about 100 more named agents. Amazon Business integrators are told to implement "bot detection and prevention mechanisms" (https://docs.business.amazon.com/page/amazon-business-data-protection-and-security-policy-for-integrations).
- Inferred, not published: Amazon likely enforces beyond robots.txt with its own in-house detection (Claude in Chrome being blocked is Trevor's report, untested). Which detection technique Amazon uses is not stated in any page read; none of the vendor pages read names Amazon as a customer.
- Unread: Amazon Conditions of Use (HTTP 503); news and court filings on Amazon and agentic shoppers (not fetched, so nothing is stated about them).

## Gap for a new product (opinion, inferred)
- Three vendors already cover large sites; the published price is mostly "contact sales", so a buyer cannot compare cost easily.
- A possible gap is small and mid-size sites, which have only free CDN-level AI-crawler controls, and a simple allow/charge/block setting per agent. Cloudflare already ships AI Crawl Control on every plan, which narrows it.
- Detection quality (Amazon-scale ML) is the hard part and is not something a note like this can judge. Needs a conversation with someone who knows the field before any decision.

## Unread
- https://datadome.co/pricing/ and `/`, `/products/bot-protect/`, `/robots.txt` (403)
- https://www.humansecurity.com/ , `/pricing`, `/platform/products/human-bot-defender` (403)
- Amazon Conditions of Use (503)
