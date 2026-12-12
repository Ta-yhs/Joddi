"""Central ORM model registry importing all 13 tables for Base.metadata discovery."""

from joddi.modules.accounts.models import Account
from joddi.modules.admin.models import ReconciliationRun
from joddi.modules.ai.models import AIConversation, AIMessage, AIToolCall
from joddi.modules.audit.models import AuditLog
from joddi.modules.beneficiaries.models import Beneficiary
from joddi.modules.fx.models import ExchangeRate
from joddi.modules.holds_fees.models import AccountHold, InterestAccrual
from joddi.modules.identity.models import (
    AuthActionToken,
    MfaStepUpToken,
    RefreshToken,
    User,
    UserMfaBackupCode,
)
from joddi.modules.ledger.models import GLAccount, JournalEntry, LedgerEntry
from joddi.modules.scheduled.models import ScheduledTransfer, ScheduledTransferRun
from joddi.modules.transactions.models import IdempotencyKey, Transaction

__all__ = [
    "Account",
    "AccountHold",
    "AIConversation",
    "AIMessage",
    "AIToolCall",
    "AuditLog",
    "AuthActionToken",
    "Beneficiary",
    "ExchangeRate",
    "GLAccount",
    "IdempotencyKey",
    "InterestAccrual",
    "JournalEntry",
    "LedgerEntry",
    "MfaStepUpToken",
    "ReconciliationRun",
    "RefreshToken",
    "ScheduledTransfer",
    "ScheduledTransferRun",
    "Transaction",
    "User",
    "UserMfaBackupCode",
]
