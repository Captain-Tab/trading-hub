"""公共判断入口。保留原公司调用方的导入路径。"""
from .company import company_method, growth_percent

__all__ = ["company_method", "growth_percent"]
