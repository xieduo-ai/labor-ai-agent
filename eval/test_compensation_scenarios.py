"""7 个新增计算场景的确定性回归测试。

只测纯计算层，不调模型、不调检索，保证金额可复算：
  probation_compensation / wage_arrears / non_compete_compensation /
  service_period_penalty / refund / minimum_wage / medical

跑法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_compensation_scenarios.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.compensation import calc_compensation  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def amount(**kwargs) -> float:
    return calc_compensation(**kwargs)["amount"]


def main() -> int:
    print("\n[1] 违法试用期")
    check(amount(scenario="probation_compensation", contract_months=24,
                 probation_months=6, probation_served_months=6,
                 regular_wage=9000) == 36000,
          "2 年期合同约定 6 个月试用期，超期 4 个月 × 9000")
    check(amount(scenario="probation_compensation", unfixed_term=True,
                 probation_months=9, regular_wage=9000) == 27000,
          "无固定期限合同 9 个月试用期，超期 3 个月 × 9000")
    try:
        amount(scenario="probation_compensation", probation_months=6, regular_wage=9000)
        check(False, "固定期限未提供合同期限应报错")
    except ValueError:
        check(True, "固定期限未提供合同期限应报错")

    print("\n[2] 欠薪本金")
    check(amount(scenario="wage_arrears", unpaid_amount=16000) == 16000,
          "直接给欠付本金")
    check(amount(scenario="wage_arrears", monthly_wage=8000, unpaid_months=2) == 16000,
          "月薪 8000 × 欠付 2 个月")
    try:
        amount(scenario="wage_arrears", monthly_wage=8000)
        check(False, "欠薪未给金额/月数应报错")
    except ValueError:
        check(True, "欠薪未给金额/月数应报错")

    print("\n[3] 竞业限制补偿")
    check(amount(scenario="non_compete_compensation", monthly_wage=8000,
                 non_compete_months=6, local_min_wage=2000) == 14400,
          "8000 × 30% × 6 个月")
    check(amount(scenario="non_compete_compensation", monthly_wage=5000,
                 non_compete_months=6, local_min_wage=2000) == 12000,
          "5000 × 30% = 1500，低于最低工资 2000，按 2000 × 6")

    print("\n[4] 服务期违约金")
    check(amount(scenario="service_period_penalty", training_cost=30000,
                 service_months=36, service_remaining_months=18) == 15000,
          "培训费 30000 × 未履行 18/36")
    check(amount(scenario="service_period_penalty", training_cost=30000,
                 service_months=36, service_remaining_months=60) == 30000,
          "未履行月数超过服务期，封顶为培训费")

    print("\n[5] 押金返还")
    check(amount(scenario="refund", deposit_amount=2000) == 2000,
          "押金 2000 全额返还")

    print("\n[6] 最低工资差额")
    check(amount(scenario="minimum_wage", monthly_wage=2000,
                 local_min_wage=2200, min_wage_months=3) == 600,
          "(2200 - 2000) × 3 个月")
    check(amount(scenario="minimum_wage", monthly_wage=3000,
                 local_min_wage=2200, min_wage_months=3) == 0,
          "工资高于最低工资，差额为 0")

    print("\n[7] 医疗期满解除")
    check(amount(scenario="medical", monthly_wage=8000, work_years=3,
                 advance_notice=True) == 32000,
          "3 年工龄 N=3，未提前通知 +1")
    check(amount(scenario="medical", monthly_wage=8000, work_years=3,
                 advance_notice=False) == 24000,
          "3 年工龄 N=3，已提前通知")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
