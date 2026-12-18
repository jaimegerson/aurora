WEEKDAYS = [(1, 'Segunda'), (2, 'Terça'), (3, 'Quarta'), (4, 'Quinta'), (5, 'Sexta'), (6, 'Sábado'), (0, 'Domingo')]
LANGS = ['Português', 'Inglês', 'Francês', 'Changana', 'Sena', 'Macua', 'Espanhol']

PROVIDER_CRITERIA = {'respeito': 'Respeito', 'pontualidade': 'Pontualidade', 'seguranca': 'Segurança', 'higiene': 'Higiene', 'conforme': 'Conforme o anunciado'}
VENUE_CRITERIA = {'limpeza': 'Limpeza', 'seguranca': 'Segurança', 'privacidade': 'Privacidade', 'preco_qualidade': 'Preço/qualidade', 'fidelidade_fotos': 'Fidelidade às fotos'}

REPORT_REASONS = {
    'menor': 'Suspeita de menor de idade',
    'trafico_coacao': 'Coação, tráfico ou exploração',
    'ajuda_urgente': 'Preciso de ajuda urgente',
    'abuso': 'Abuso ou ameaças',
    'fraude': 'Fraude / perfil falso',
    'conteudo': 'Conteúdo impróprio ou fotos de terceiros',
    'outro': 'Outro',
}
URGENT_REASONS = {'menor', 'trafico_coacao', 'ajuda_urgente'}

FEATURES = {
    'chat.start': 'Iniciar conversas',
    'filters.advanced': 'Filtros avançados',
    'venue.listing': 'Listagem de guest house',
    'venue.highlight': 'Destaque de guest house',
    'provider.highlight': 'Destaque de perfil',
}
# Preços "em sombra" (MZN) — só para simulação de receita.
SHADOW_PRICES = {'chat.start': 20, 'filters.advanced': 150, 'venue.listing': 1500, 'venue.highlight': 800, 'provider.highlight': 500}

FLAG_DEFAULTS = {
    'billing_enabled': '0', 'billing_start_date': '', 'trial_days': '30', 'trial_credits': '10', 'trial_conversations': '0',
    'grace_days': '3', 'booking_cancel_hours': '6', 'sla_verification_hours': '24', 'sla_photo_hours': '12', 'daily_chat_limit': '30',
}

ABUSIVE_TERMS = ['vou te matar', 'mato-te', 'vou-te bater', 'vou te bater', 'sei onde moras', 'vadia', 'idiota', 'estúpida', 'lixo', 'nojenta']
MINOR_TERMS = ['menor de idade', 'menor de 18', 'criança', 'colegial', 'novinha', 'menina de escola', 'adolescente', 'ainda estudo na escola']
MINOR_AGE_REGEX = r'\b(?:[89]|1[0-7])\s*(?:anos|aninhos)\b'
