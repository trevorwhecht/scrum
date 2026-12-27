# Parts-buying routes for an AI agent: what is allowed (truck and van repairs)

Read 2026-12-20 with plain `curl` on public documentation, terms and robots.txt files only. Nothing was bought, signed up for or requested. US dollars. "Unread" means the page refused or could not be read, so no claim is made about it.

Marks: `allowed` / `forbidden` / `not stated` for an AI agent. A route that merely works technically is never `allowed` for that reason. Amazon blocking Claude in Chrome is Trevor's report and was not tested.

## Summary table

| # | Route | Exists | Can do | Who can get it | Cost | Mark |
|---|---|---|---|---|---|---|
| 1 | Amazon MCP server / Claude connector | Docs-only MCP exists; no shopping connector found | Search and read Amazon Business API docs only | Anyone (no auth) | Free | not stated |
| 2 | Amazon Business API | Yes | Product search, cart, ordering | Approved integrators only | No fee stated | not stated |
| 3 | Product Advertising API / Creators API | PA-API retired; Creators API replaces it | Search, get items, variations, browse nodes; no cart or order listed | Accepted Associates | No fee stated | not stated |
| 4 | Claude in Safari | No public doc found | Unknown | Unknown | Unknown | not stated |
| 5 | Hand-off (Claude finds, Trevor buys) | Yes, no tooling | Find part and part number; Trevor buys | Anyone | $0 plus part price | not stated (depends on seller) |
| 6 | RockAuto | Site only, no public API found | Catalog by vehicle, cart, order | Anyone, account optional | No fee; parts and shipping per order | not stated |
| 7 | FCP Euro | Site only | Catalog, cart, order | Anyone | Free shipping over $49 | forbidden |
| 8 | NAPA | Site only | Unread | Unread | Unread | not stated |
| 9 | O'Reilly | Site only | Unread | Unread | Unread | not stated |

## 1. Official Amazon MCP server or Claude connector
- Exists: the "Amazon Business Integrations MCP Server" (npm `@amazonbusiness/ab-integrations-mcp-server`). It has two tools, `search-documentation` and `read-documentation`; it helps write code and cannot search products, price, cart or order. It "does not require authentication" and is rate limited. Source: https://developer-docs.amazon.com/amazon-business/docs/amazon-business-integrations-mcp-server (read 2026-12-20).
- Claude connector: the public directory page https://claude.com/connectors (read 2026-12-20, only the first ~17 kB of a script-heavy page) showed a third-party "Amazon Ads Optimizer" for advertisers and no Amazon shopping or Amazon-published connector. This is not proof of absence.
- Mark: `not stated` for buying (it is not a buying route). The page says "Amazon's Conditions of Use apply." Those conditions (https://www.amazon.com/gp/help/customer/display.html?nodeId=508088 and `...nodeId=GLSBYFE9MGKKQXXM`) returned HTTP 503 twice and are unread.

## 2. Amazon Business API
- Exists: Product Search, Cart and Ordering APIs are listed in the docs. Ordering "synchronous order response" returns order identifiers. Source: https://developer-docs.amazon.com/amazon-business/ and .../docs/ordering-api-overview (2026-12-20).
- Who: "To access Amazon Business APIs, you need approval from the Amazon Business team." A 10-15 minute questionnaire; "You cannot self-select Amazon Business API roles." Source: .../docs/onboarding-overview. Ordering onboarding "takes four to six weeks" and needs Amazon SNS set up, groups and users in a purchasing system, and a commercial shipping address (rejection code text for residential addresses). The docs describe apps on "authorized and Amazon-approved third-party sites", so it is aimed at procurement and shopping-site builders, not a person's own agent.
- Sales minimum for the account: not stated. Order rejection codes mention per-offer minimums (one text cites a $25 minimum purchase).
- Cost: no API fee on the pages read; SNS has "no cost in setting up access ... the subscription cost is based on usage".
- Terms: the integrations policy page read (https://docs.business.amazon.com/page/amazon-business-data-protection-and-security-policy-for-integrations) says integrators "must prevent automated scraping, extraction, or replication of Amazon Business Information by implementing controls such as bot detection". It says nothing about AI agents placing orders. Mark: `not stated`.

## 3. Product Advertising API and its replacement
- PA-API 5 is retired: "has been deprecated and is being replaced by the Creators API"; calls get "HTTP/1.1 403 Forbidden ... Product Advertising API is deprecated." Source: https://webservices.amazon.com/paapi5/documentation/ (2026-12-20).
- Replacement: Creators API (https://affiliate-program.amazon.com/creatorsapi/docs/en-us/introduction). Operations in its docs navigation: SearchItems, GetItems, GetVariations, GetBrowseNodes. No cart or order operation is listed. It returns catalog data, with no vehicle-fit check.
- Who: needs an Amazon Associates account that has "received final acceptance"; "sign up is available only to associates who have referred qualified sales"; only the primary owner can create an application; max 2 apps (https://affiliate-program.amazon.com/creatorsapi/docs/en-us/onboarding/register-for-creators-api and .../frequently-asked-questions). Cost: no fee stated on those pages.
- Terms (Associates Operating Agreement, https://affiliate-program.amazon.com/help/operating/policies, 2026-12-20): "You will not, and will not allow any third party to, use Program Content to, directly or indirectly, develop or improve large language or multimodal models, machine learning models or related technology." Also "You will not directly or indirectly purchase any Product(s) ... through Special Links, whether for your use or for the use of any other person". So an affiliate link must not be used for Trevor's own purchase.
- Mark: `not stated` for an agent buying; the terms above limit using the data for model building and self-purchase via affiliate links.

## 4. Claude in Safari
- Not found. The Claude Help Center sitemap (https://support.claude.com/sitemap.xml, 2026-12-20) lists Claude in Chrome, a built-in Cowork browser and a cloud browser, and no Safari article; `.../articles/claude-in-safari` returned 404. Its existence, abilities and cost are unconfirmed.
- Anthropic says its hosted browsers carry a `Claude-Agent` token in the User-Agent so sites can "choose whether to allow it" (https://support.claude.com/en/articles/18234133-how-do-anthropic-hosted-browsers-identify-themselves-when-they-browse-the-web-on-a-user-s-behalf).
- Mark: `not stated`. Even if it loads Amazon pages, that does not make it allowed.

## 5. Hand-off: Claude finds the part, Trevor buys from a link
- Exists with no tooling. Claude works out the part number and fit from what Trevor shows it (a seller catalog page he opens, a screenshot, a VIN decode he supplies), then Trevor opens the seller link and pays. Cost $0 plus the part.
- Whether an agent may read a given seller's pages depends on that seller (routes 6-9). Mark: `not stated`.

## 6. RockAuto
- Exists as a website; no public API, affiliate or terms page was found. Catalog is by year, make, model, engine; an account is optional ("Account (Optional)"). Fit help: https://www.rockauto.com/help/?page=1 ("we strongly recommend using the Part Catalog tab to confirm fit"). Cost: no account fee; shipping is per order and was not read.
- Terms: `/en/info/terms` returned the catalog home page, not terms; no terms page was found. robots.txt (https://www.rockauto.com/robots.txt) disallows `ClaudeBot`, `Bytespider`, `Sogou web spider` and `GoogleOther` from `/`, and all agents from `/info/` and `/cgi-bin/`.
- Mark: `not stated` (terms unread). robots.txt blocks Anthropic's crawler, so do not let Claude crawl the catalog.

## 7. FCP Euro
- Exists as a website; no API found. Sells European-make parts, free shipping over $49 and a "Lifetime Replacement" guarantee (https://www.fcpeuro.com/, 2026-12-20); fit by "My Garage" vehicle. Catalog may not cover a given truck or van.
- Terms (https://www.fcpeuro.com/terms-of-service): "any use of data mining, robots, or similar gathering and extraction tools is strictly prohibited."
- Mark: `forbidden` for automated agent browsing.

## 8. NAPA
- https://www.napaonline.com/en/terms-of-use and `/en/terms-and-conditions` returned HTTP 403: unread. robots.txt (https://www.napaonline.com/robots.txt) names only CazoodleBot, MJ12bot, dotbot, Gigabot and AhrefsBot besides `*`; it blocks cart, checkout and account paths. Mark: `not stated`.

## 9. O'Reilly Auto Parts
- https://www.oreillyauto.com/terms-of-use, `/terms` and `/robots.txt` returned HTTP 403: unread. Not retried with another user agent. Mark: `not stated`.

## Findings
- No route found lets an AI agent place a retail order on its own: Amazon Business ordering is approval-gated for integrators; the Creators API has no order step; Claude in Safari is unconfirmed; FCP Euro forbids robots; RockAuto, NAPA and O'Reilly terms are unread.
- Amazon's robots.txt (https://www.amazon.com/robots.txt, read 2026-12-20) disallows `/` for Claude-User, ClaudeBot, Claude-Web, ChatGPT-User and many other AI agents. This is a signal, not terms, so Amazon routes stay `not stated`, but Claude browsing Amazon is plainly unwelcome.

## Recommendation
Recommended: route 5 using RockAuto as the catalog (hand-off, Trevor buys).
- Cost: $0 tooling, plus parts and shipping at RockAuto.
- Setup: none. Trevor opens his saved vehicle in the RockAuto catalog and shares the part page or number; Claude compares part numbers, brands and prices he pastes. Before letting Claude read RockAuto itself, read RockAuto's actual terms (unread here).
- Fit check: Trevor selects his own vehicle (year, make, model, engine, VIN where the site asks) in the catalog; Claude confirms the part number matches that vehicle's listing and any application notes ("fits only with ..."). This report guesses no year, make or model.
- Final purchase: always waits for Trevor's OK; Claude never pays or submits an order.

Runner-up: route 5 with in-store pickup at NAPA or O'Reilly. Claude supplies part numbers and cross-references; Trevor orders or buys at the counter, where staff also check fit by VIN. Cost: $0 tooling plus parts. Setup: none. Their terms are unread, so Claude should not browse their sites.

Not recommended now: Amazon Business API (4 to 6 week approval and SNS setup, built for integrators, order step needs Trevor's OK anyway).

## Unread pages
- Amazon Conditions of Use (HTTP 503, twice), NAPA terms (403), O'Reilly terms and robots.txt (403), RockAuto terms (not found), Claude in Safari (not found), FCP Euro shipping page (404).
