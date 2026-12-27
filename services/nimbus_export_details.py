"""Resolve project fields for a new sheet row without mutating Forms snapshots."""
from collections import defaultdict


INACTIVE = {"cancelled", "canceled", "draft", "price_offer"}


def number(value):
    text = str(value or "").strip()
    return text if text.isascii() and text.isdigit() and text.strip("0") else ""


def company_id(value):
    text = number(value)
    return text.zfill(9) if len(text) in (8, 9) else ""


class ProjectIndex:
    def __init__(self, cards):
        self.orders = defaultdict(list)
        for card in cards:
            company = company_id(card.get("business_id"))
            if (company and number(card.get("project_number"))
                    and card.get("status") not in INACTIVE
                    and card.get("project_completion") != "business_id"):
                self.orders[company].append(card)

    def for_export(self, card):
        if card.get("status") in INACTIVE:
            return card
        project = number(card.get("project_number"))
        site = number(card.get("site_number"))
        manager = card.get("project_manager") or {}
        if project and site and str(manager.get("name") or "").strip():
            return card
        matches = [other for other in self.orders.get(company_id(card.get("business_id")), ())
                   if other.get("order_number") != card.get("order_number")
                   and (not project or number(other.get("project_number")) == project)
                   and (not site or number(other.get("site_number")) == site)]
        projects = {number(other["project_number"]) for other in matches}
        if len(projects) != 1:
            return card
        result = dict(card)
        if not project:
            result["project_number"] = projects.pop()
        sites = {number(other.get("site_number")) for other in matches} - {""}
        if not site and len(sites) == 1:
            result["site_number"] = sites.pop()
        names = {str((other.get("project_manager") or {}).get("name") or "").strip()
                 for other in matches} - {""}
        if not str(manager.get("name") or "").strip() and len(names) == 1:
            result["project_manager"] = {**manager, "name": names.pop()}
        return result
