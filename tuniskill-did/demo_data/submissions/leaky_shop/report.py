import pandas as pd


def monthly_report(rows):
    frame = pd.DataFrame(rows)
    summary = {}
    for month, group in frame.groupby("month"):
        if len(group) == 0:
            continue
        summary[month] = group["amount"].sum()
    return summary
