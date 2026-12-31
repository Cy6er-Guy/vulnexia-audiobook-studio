"""Estimate one-worker capacity from measured complete jobs; never changes settings."""
import argparse
import json
import math

def estimate(long_minutes,short_minutes,long_gib,short_gib,free_gib,
             days=8,reserve_gib=8,peak_extra_gib=0,transient_ram_gib=0,ram_budget_gib=0):
    positive=(long_minutes,short_minutes,long_gib,short_gib,free_gib,days,reserve_gib)
    nonnegative=(peak_extra_gib,transient_ram_gib,ram_budget_gib)
    if any(not math.isfinite(x) or x<=0 for x in positive) or any(not math.isfinite(x) or x<0 for x in nonnegative) or days<8:
        raise ValueError("Mesures positives finies et au moins 8 jours de rétention requis.")
    daily_minutes=6*long_minutes+20*short_minutes
    time_budget=1440*.8
    daily_gib=6*long_gib+20*short_gib
    disk_needed=days*daily_gib+reserve_gib+peak_extra_gib
    ram_known=transient_ram_gib>0 and ram_budget_gib>0
    return dict(long_per_day=6,short_per_day=20,daily_minutes=round(daily_minutes,2),
                time_budget_minutes=time_budget,time_ok=daily_minutes<=time_budget,
                daily_retained_gib=round(daily_gib,3),disk_needed_gib=round(disk_needed,3),
                disk_ok=disk_needed<=free_gib,ram_ok=(transient_ram_gib<=ram_budget_gib if ram_known else None),
                technical_estimate_ok=daily_minutes<=time_budget and disk_needed<=free_gib and ram_known and transient_ram_gib<=ram_budget_gib,
                activation_authorized=False,
                note="Estimate only: include LLM, all media, upload, retries, retained caches and cleanup delays. Review quotas and prolonged tests separately.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("long-minutes","short-minutes","long-gib","short-gib","free-gib"):
        p.add_argument("--"+name,type=float,required=True)
    for name,default in (("days",8),("reserve-gib",8),("peak-extra-gib",0),("transient-ram-gib",0),("ram-budget-gib",0)):
        p.add_argument("--"+name,type=float,default=default)
    a=p.parse_args()
    result=estimate(**vars(a))
    print(json.dumps(result,indent=2))
    return 0 if result["technical_estimate_ok"] else 2

if __name__=="__main__":
    raise SystemExit(main())
