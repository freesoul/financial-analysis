I want to create a project that is a comprehensive economy and financial tool to assess exhaustively stocks within their ecosystem.

This project should make strong use of AI in order to determine the relevant particular data for the case study, while using also some prefixed constraints to ensure quality. It should be able to gather a lot of information from reliable sources as needed, and preprocess it to make life a bit easier to the AI models, without compromising it and allowing the project to be flexible enough to handle never-seen stocks.

The idea of this project is a financial framework that allows a top-down analysis from macroeconomy to detailed analysis of particular stocks, in order to craft, assess, and rebalance ideal portfolios.

The top-down analysis should include:
- Macroeconomy (interest rates, inflation, employment... recession/crash risks, VIX volume and fluctuations, etc)
- Geopolitics and news (and their impact in resources, export/import tarifs, etc; and how likely are to last for how long)
- Sectors and cycles (to take advantage on what)
- Fundamental analysis of stocks (financial statement, income, balance sheet, cash flow; thesis, guidance, main businesses, and dependencies of each business).
- Stock business dependencies (commodities, laws, etc, used to compute more realistic or better valuations)


One of the most critical parts of this project is the data gathering.
We need to have reliable sources of data, including:
- Reliable news and macroeconomy data.
- Reliable per-sector data (for seeing which sector is down, and contrasting individual stock metrics against sector too)
- Reliable US, US, Asia, and world wide stock recent financial statement data (Edgar or third-party) and reports (used for later valuation and dependency analysis).
- Reliable price and volume historics.
- Reliable stock screening tool.
- Third-party independent analyst ratings, forecatss and valuations (for contrast and common-sense crosschecks against our own independent valuations)
- A reliable way of finding Similar comparable stocks (eg. RACE is luxury more than vehicle company, find other luxury stocks then)


This project should find a balance between structure and flexibility, so that:
- Templates will be used for different valuation models, for red-flags assessment, etc.
- OpenAI calls will be used for determining anything that is too dynamic to be hardcoded (for instance, determining recursively the dependencies of a business, such as which commodities, oil, metals, etc, they may depend on)

The top-down analysis should cache data at each layer, with a reasonable life time.

The top-down analysis should try to standarize, cache and reuse everything that may be useful for later analysis of other stocks, and integrate the gathered data. For instance, several stocks may depend on oil, and oil may depend on some geopolitics or news determined earlier.

One of the highest level last steps or tool of the project will be to run the analysis on an existing portfolio.

A plus, will be the option to use the screener to allow the framework to not just rebalance or remove stocks to the portfolio working on, but also suggest additions as needed.

The portfolio analysis part should include suggestions regarding how much to allocate in which assets of course, but also what to keep in bonds, precious metals, cash, crypto, and so on.

The valuation of the stock will use and integrate everything pertinent, and make strong use of AI as needed, in order to perform the best most accurate result possible.

A particular stock analysis must include :
- Financial statement and fundamental analysis.
- Peer stocks and sector comparative analysis.
- Guidance analisys.
- Management analysis.
- Management analysis.
- Stock dependency analysis.
- Geopolitical risk analysis against stock dependencies.
- Macroeconomy influence, risks and opportunities.
- Impact of state and forecast on sectors.
- Particular reliable news.
- Independent valuation.
- Red flag analysis on fundamentals and management.


Craft a comprehensive prompt and development plan, that will allow to create such a project. I want you to include the particular data sources to use, the recursivity methodology on stock dependencies detail, the fresh data reuse across stocks, and any detail that may help the development later.

The technical aspects do not matter at this stage, but the project will be developed on python, include tests, cache where pertinent, and a cli so i can run different useful commands easily.

The creation of the different valuation templates should also represent some step in here.

Any third-party service requiring API payment is fine, as long as it is not too expensive.

Create a plan with clear steps.