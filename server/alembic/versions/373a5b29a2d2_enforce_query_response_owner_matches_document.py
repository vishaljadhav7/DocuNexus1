"""enforce that a query response's user owns the document

Revision ID: 373a5b29a2d2
Revises: 66c1cf3f25b6
Create Date: 2026-12-15 10:15:00.000000

query_responses(document_id, user_id) must match documents(id, user_id), so a
response can never point at a document owned by someone else.

Run this first and expect 0 before upgrading:
  SELECT COUNT(*) FROM query_responses q
  JOIN documents d ON d.id = q.document_id
  WHERE q.user_id <> d.user_id;
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '373a5b29a2d2'
down_revision: Union[str, Sequence[str], None] = '66c1cf3f25b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # A foreign key can only target columns that have a unique constraint.
    op.create_unique_constraint('uq_documents_id_user_id', 'documents', ['id', 'user_id'])
    op.drop_constraint('query_responses_document_id_fkey', 'query_responses', type_='foreignkey')
    op.create_foreign_key('fk_query_responses_document_owner',
                          'query_responses', 'documents',
                          ['document_id', 'user_id'], ['id', 'user_id'],
                          ondelete='CASCADE')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_query_responses_document_owner', 'query_responses', type_='foreignkey')
    op.create_foreign_key('query_responses_document_id_fkey',
                          'query_responses', 'documents',
                          ['document_id'], ['id'],
                          ondelete='CASCADE')
    op.drop_constraint('uq_documents_id_user_id', 'documents', type_='unique')