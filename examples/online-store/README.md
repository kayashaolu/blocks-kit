# Pottery Shop

A potter wants to sell her pieces online, and to get a true sales report every morning.
**Category:** business and transactions. The page is [PROMPT.md](PROMPT.md).

- **Service**: shows the shop and takes orders. **Relational Database**: pieces, orders and payments, and the rules that must never break.
- **File Store**: photos and finished reports.
- **Queue** and **Worker**: reports wait in line and are made apart from the shop, so that customers are not slowed down. Two more Workers charge the cards and look which reports are due.
- Outside: the **User**, a card company and an email company (**External Service**), and **Time**, for the report at 7.

Built from this page by an AI tool, then checked independently. It failed the first check and passed the second with findings. Read CHECK.md before you copy it.
