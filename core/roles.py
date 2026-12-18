# RBAC do painel: papel -> permissões ('*' = tudo)
ROLE_PERMS = {
    'super_admin': ['*'],
    'moderator': ['moderation', 'reviews', 'reports', 'profiles'],
    'verifier': ['verification', 'profiles'],
    'support': ['clients', 'reports', 'profiles', 'content'],
    'finance': ['finance'],
}
ROLE_LABELS = {'super_admin': 'Super-admin', 'moderator': 'Moderador', 'verifier': 'Verificador', 'support': 'Suporte', 'finance': 'Financeiro'}
