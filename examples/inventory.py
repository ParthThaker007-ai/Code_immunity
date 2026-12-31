def reorder_report(stock, daily_use):
    report = {}
    for item, qty in stock.items():
        report[item] = qty // daily_use[item]
    return report

stock = {"bearing": 40, "belt": 12, "filter": 30}
daily_use = {"bearing": 5, "belt": 0, "filter": 3}
print(reorder_report(stock, daily_use))
