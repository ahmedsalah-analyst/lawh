"""User-facing errors.

Every failure that reaches the UI is a ``LawhError``: an Arabic ``message`` the
user can act on, plus technical ``details`` shown only behind the "تفاصيل" button.
``details`` may contain table data (e.g. a duplicate value), so it is never logged;
only ``code`` is.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass

import pymysql


class LawhError(Exception):
    def __init__(self, message: str, details: str = "", code: int | None = None):
        super().__init__(message)
        self.message = message
        self.details = details
        self.code = code

    def to_dict(self) -> dict:
        return {"message": self.message, "details": self.details, "code": self.code}


class ReadOnlyTableError(LawhError):
    def __init__(self, table: str):
        super().__init__(
            f"الجدول «{table}» ليس له مفتاح أساسي، لذلك يُعرض للقراءة فقط "
            "حتى لا يُعدَّل أو يُحذف صف غير الذي تقصده."
        )


class RowChangedError(LawhError):
    def __init__(self, details: str = ""):
        super().__init__(
            "لم يُحفظ أي تغيير: أحد الصفوف تغيّر أو حُذف منذ تحميل الجدول. "
            "أعد تحميل الجدول ثم حاول مرة أخرى.",
            details,
        )


@dataclass(frozen=True)
class SqlWarning:
    kind: str  # "update_all" | "delete_all" | "drop" | "truncate"
    message: str
    statement: str


class ConfirmationRequired(LawhError):
    """Raised before running SQL that can destroy data; the UI asks, then re-runs with confirmed=True."""

    def __init__(self, warnings: list[SqlWarning]):
        super().__init__("هذا الأمر قد يغيّر أو يحذف بيانات كثيرة. هل تريد المتابعة؟")
        self.warnings = warnings

    def to_dict(self) -> dict:
        d = super().to_dict()
        d["warnings"] = [{"kind": w.kind, "message": w.message, "statement": w.statement} for w in self.warnings]
        return d


_GENERIC = "حدث خطأ في قاعدة البيانات."

MESSAGES: dict[int, str] = {
    1045: "اسم المستخدم أو كلمة المرور غير صحيحة.",
    1044: "ليس لديك صلاحية للوصول إلى قاعدة البيانات هذه.",
    1142: "ليس لديك صلاحية لتنفيذ هذه العملية على هذا الجدول.",
    1143: "ليس لديك صلاحية على هذا العمود.",
    1227: "ليس لديك الصلاحية المطلوبة لهذه العملية.",
    2003: "تعذّر الوصول إلى الخادم. تأكد من العنوان والمنفذ، ومن أن الخادم يعمل.",
    2005: "عنوان الخادم غير معروف. تأكد من كتابته بشكل صحيح.",
    2006: "انقطع الاتصال بالخادم. حاول مرة أخرى.",
    2013: "انقطع الاتصال بالخادم أثناء العملية. حاول مرة أخرى.",
    2061: "الخادم يتطلب اتصالاً مشفّراً لهذا المستخدم. فعّل خيار «اتصال مشفّر».",
    1049: "قاعدة البيانات غير موجودة.",
    1046: "اختر قاعدة بيانات أولاً، أو اكتب اسمها قبل اسم الجدول (مثل: shop.orders).",
    1146: "الجدول غير موجود. ربما حُذف أو تغيّر اسمه.",
    1054: "اسم عمود غير موجود.",
    1050: "يوجد جدول بهذا الاسم مسبقاً.",
    1062: "هذه القيمة موجودة مسبقاً في عمود لا يقبل التكرار.",
    1064: "صياغة أمر SQL غير صحيحة.",
    1048: "هذا العمود لا يقبل أن يكون فارغاً.",
    1364: "يجب إدخال قيمة لعمود إلزامي ليس له قيمة افتراضية.",
    1366: "القيمة لا تناسب نوع العمود، مثل نص في عمود أرقام.",
    1292: "صيغة التاريخ أو القيمة غير صحيحة لهذا العمود.",
    1265: "القيمة لا تناسب نوع العمود.",
    1406: "النص أطول من المسموح في هذا العمود.",
    1264: "الرقم خارج النطاق المسموح لهذا العمود.",
    1451: "لا يمكن الحذف أو التعديل: توجد بيانات في جداول أخرى مرتبطة بهذا الصف.",
    1452: "القيمة غير موجودة في الجدول المرتبط بهذا العمود.",
    1205: "الصف مقفل من عملية أخرى. حاول بعد قليل.",
    1213: "تعارض مع عملية أخرى على نفس البيانات. حاول مرة أخرى.",
}


def translate(exc: BaseException) -> LawhError:
    """Map any exception from the DB layer to a LawhError with an Arabic message."""
    if isinstance(exc, LawhError):
        return exc
    if isinstance(exc, pymysql.err.MySQLError):
        code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
        text = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
        message = MESSAGES.get(code, _GENERIC)
        if code == 2059 or "secure connection" in text.lower():
            message = MESSAGES[2061]
        details = f"{code}: {text}" if code is not None else text
        return LawhError(message, details, code)
    if isinstance(exc, RuntimeError) and "cryptography" in str(exc):
        return LawhError(MESSAGES[2061], str(exc))
    details = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, (ConnectionError, TimeoutError, socket.gaierror)):
        return LawhError(MESSAGES[2003], details, 2003)
    if isinstance(exc, PermissionError):
        return LawhError("الملف مفتوح في برنامج آخر (مثل Excel) أو لا تملك صلاحية عليه. "
                         "أغلقه ثم حاول مرة أخرى.", details)
    if isinstance(exc, FileNotFoundError):
        return LawhError("الملف غير موجود. ربما نُقل أو حُذف.", details)
    if isinstance(exc, OSError):
        return LawhError("تعذّر قراءة الملف أو الكتابة فيه.", details)
    return LawhError("حدث خطأ غير متوقع.", details)
