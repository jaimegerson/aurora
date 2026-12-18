from datetime import date

from django.conf import settings
from django.db import models
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from . import files


class City(models.Model):
    name = models.CharField(max_length=80)
    slug = models.SlugField(unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'cities'

    def __str__(self): return self.name


class Zone(models.Model):
    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name='zones')
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    def __str__(self): return self.name


class Service(models.Model):
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    def __str__(self): return self.name


class Amenity(models.Model):
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'amenities'

    def __str__(self): return self.name


class ProviderQuerySet(models.QuerySet):
    def listed(self):
        """Visível nas listagens: ativo, não pausado e com pelo menos 2 fotos aprovadas."""
        return (self.filter(status='active', user__status='active').exclude(availability_status='paused')
                .annotate(_approved=Count('media', filter=Q(media__moderation_state='approved'), distinct=True))
                .filter(_approved__gte=2))


class ProviderProfile(models.Model):
    AVAIL = [('available', 'Disponível'), ('busy', 'Ocupada'), ('paused', 'Pausada')]
    STATUS = [('draft', 'Rascunho'), ('in_verification', 'Em verificação'), ('active', 'Ativo'), ('suspended', 'Suspenso'), ('archived', 'Arquivado')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    display_name = models.CharField(max_length=60)
    birth_date = models.DateField()
    bio = models.TextField(blank=True, max_length=1500)
    city = models.ForeignKey(City, null=True, blank=True, on_delete=models.SET_NULL)
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL)
    show_age = models.BooleanField(default=False)
    height_cm = models.PositiveSmallIntegerField(null=True, blank=True)
    languages = models.CharField(max_length=200, blank=True)  # 'Português,Inglês'
    services = models.ManyToManyField(Service, blank=True)
    limits = models.TextField(blank=True, max_length=800)
    availability_status = models.CharField(max_length=10, choices=AVAIL, default='available')
    show_contact = models.BooleanField(default=False)
    contact_phone = models.CharField(max_length=20, blank=True)
    who_can_contact = models.CharField(max_length=10, default='all')
    status = models.CharField(max_length=20, choices=STATUS, default='draft', db_index=True)
    verified = models.BooleanField(default=False)
    rating_avg = models.FloatField(default=0)
    rating_count = models.PositiveIntegerField(default=0)
    rank_score = models.FloatField(default=0, db_index=True)
    highlighted_until = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ProviderQuerySet.as_manager()

    def __str__(self): return self.display_name

    @property
    def age(self) -> int:
        t = date.today()
        b = self.birth_date
        return t.year - b.year - ((t.month, t.day) < (b.month, b.day))

    @property
    def language_list(self): return [x for x in self.languages.split(',') if x]

    @property
    def is_highlighted(self): return bool(self.highlighted_until and self.highlighted_until > timezone.now())

    @property
    def approved_media(self): return [m for m in self.media.all() if m.moderation_state == 'approved']

    def get_absolute_url(self): return reverse('provider_detail', args=[self.pk])


class ProviderPrivate(models.Model):
    """Dados privados de verificação. Ficheiros cifrados; acesso só a verificadores (com registo de auditoria)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='private')
    legal_name = models.CharField(max_length=120, blank=True)
    doc_path = models.CharField(max_length=200, blank=True)
    selfie_path = models.CharField(max_length=200, blank=True)
    liveness_code = models.CharField(max_length=8, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    decision = models.CharField(max_length=12, default='pending')
    decision_note = models.TextField(blank=True)


class VenueQuerySet(models.QuerySet):
    def listed(self):
        return (self.filter(status='active')
                .annotate(_approved=Count('media', filter=Q(media__moderation_state='approved'), distinct=True))
                .filter(_approved__gte=1))


class Venue(models.Model):
    STATUS = ProviderProfile.STATUS
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='venues')
    name = models.CharField(max_length=100)
    responsible_name = models.CharField(max_length=80)
    nuit = models.CharField(max_length=20, blank=True)
    business_doc_path = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True, max_length=1500)
    address = models.CharField(max_length=200, blank=True)
    lat = models.FloatField(null=True, blank=True)
    lng = models.FloatField(null=True, blank=True)
    city = models.ForeignKey(City, null=True, blank=True, on_delete=models.SET_NULL)
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL)
    price_mzn = models.PositiveIntegerField(default=0)
    room_type = models.CharField(max_length=60, blank=True)
    amenities = models.ManyToManyField(Amenity, blank=True)
    rules = models.TextField(blank=True, max_length=1000)
    opening_hours = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    whatsapp = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    access_policy = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default='draft', db_index=True)
    verified = models.BooleanField(default=False)
    decision_note = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    submitted_at = models.DateTimeField(null=True, blank=True)
    rating_avg = models.FloatField(default=0)
    rating_count = models.PositiveIntegerField(default=0)
    rank_score = models.FloatField(default=0, db_index=True)
    highlighted_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = VenueQuerySet.as_manager()

    def __str__(self): return self.name

    @property
    def is_highlighted(self): return bool(self.highlighted_until and self.highlighted_until > timezone.now())

    @property
    def approved_media(self): return [m for m in self.media.all() if m.moderation_state == 'approved']

    def get_absolute_url(self): return reverse('venue_detail', args=[self.pk])


class Media(models.Model):
    """Fotos: armazenadas fora de /static e /media, servidas por view que verifica a moderação."""
    STATES = [('pending', 'Em análise'), ('approved', 'Aprovada'), ('rejected', 'Rejeitada')]
    profile = models.ForeignKey(ProviderProfile, null=True, blank=True, on_delete=models.CASCADE, related_name='media')
    venue = models.ForeignKey(Venue, null=True, blank=True, on_delete=models.CASCADE, related_name='media')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    image = models.ImageField(upload_to='photos/', storage=files.get_private_storage)
    caption = models.CharField(max_length=80, blank=True)
    moderation_state = models.CharField(max_length=10, choices=STATES, default='pending', db_index=True)
    moderated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    moderated_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    @property
    def owner_label(self): return self.profile.display_name if self.profile_id else (self.venue.name if self.venue_id else '—')
    @property
    def owner_kind(self): return 'prestadora' if self.profile_id else 'guest house'

    def get_absolute_url(self): return reverse('media_file', args=[self.pk])


class Availability(models.Model):
    profile = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name='availabilities')
    weekday = models.PositiveSmallIntegerField()  # 0 = domingo (convenção JS/Laravel); ver now_weekday()
    start = models.TimeField()
    end = models.TimeField()


class Conversation(models.Model):
    STATUS = [('requested', 'Pedido'), ('accepted', 'Aceite'), ('declined', 'Recusada'), ('closed', 'Fechada')]
    client = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conv_as_client')
    provider = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conv_as_provider')
    status = models.CharField(max_length=10, choices=STATUS, default='requested')
    contact_shared = models.BooleanField(default=False)
    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('client', 'provider')]

    def involves(self, u): return u.pk in (self.client_id, self.provider_id)
    def other(self, u): return self.provider if u.pk == self.client_id else self.client


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    body = models.TextField(max_length=1000)
    system = models.BooleanField(default=False)
    flagged = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']


class Booking(models.Model):
    STATUS = [('proposed', 'Proposta'), ('confirmed', 'Confirmada'), ('declined', 'Recusada'), ('cancelled', 'Cancelada'), ('completed', 'Concluída')]
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='bookings')
    client = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    provider = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    venue = models.ForeignKey(Venue, null=True, blank=True, on_delete=models.SET_NULL)
    starts_at = models.DateTimeField()
    zone_note = models.CharField(max_length=160, blank=True)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    client_accepted_at = models.DateTimeField(null=True, blank=True)
    provider_accepted_at = models.DateTimeField(null=True, blank=True)
    client_done_at = models.DateTimeField(null=True, blank=True)
    provider_done_at = models.DateTimeField(null=True, blank=True)
    venue_state = models.CharField(max_length=10, default='none')  # none | pending | confirmed | declined
    status = models.CharField(max_length=10, choices=STATUS, default='proposed', db_index=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def both_accepted(self): return bool(self.client_accepted_at and self.provider_accepted_at)
    @property
    def venue_ok(self): return not self.venue_id or self.venue_state == 'confirmed'
    def involves(self, u): return u.pk in (self.client_id, self.provider_id)


class Review(models.Model):
    STATUS = [('published', 'Publicada'), ('pending', 'Pendente'), ('removed', 'Removida')]
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='reviews')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    target_type = models.CharField(max_length=10)  # provider | venue
    provider = models.ForeignKey(ProviderProfile, null=True, blank=True, on_delete=models.CASCADE, related_name='reviews')
    venue = models.ForeignKey(Venue, null=True, blank=True, on_delete=models.CASCADE, related_name='reviews')
    criteria = models.JSONField(default=dict)
    stars = models.FloatField()
    comment = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='published', db_index=True)
    reply = models.TextField(blank=True)
    contest_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('booking', 'author', 'target_type')]
        ordering = ['-created_at']


class Report(models.Model):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports_made')
    target_type = models.CharField(max_length=10, blank=True)  # user | venue | message | review | media
    target_id = models.PositiveBigIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=20)
    priority = models.PositiveSmallIntegerField(default=3)  # 1 = urgência máxima
    details = models.TextField(blank=True)
    status = models.CharField(max_length=10, default='open', db_index=True)  # open | in_review | resolved | dismissed
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    resolution = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['priority', 'created_at']


class Block(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocks_made')
    blocked = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocks_received')

    class Meta:
        unique_together = [('user', 'blocked')]


class Favorite(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    target_type = models.CharField(max_length=10)
    target_id = models.PositiveBigIntegerField()

    class Meta:
        unique_together = [('user', 'target_type', 'target_id')]


class AuditLog(models.Model):
    """Registo imutável, encadeado por hash: sem updates nem deletes."""
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    action = models.CharField(max_length=80)
    subject_type = models.CharField(max_length=20, blank=True)
    subject_id = models.PositiveBigIntegerField(null=True, blank=True)
    meta = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64, blank=True)
    hash = models.CharField(max_length=64)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ['-id']

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError('O registo de auditoria é imutável.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError('O registo de auditoria é imutável.')


class SupportContact(models.Model):
    label = models.CharField(max_length=100)
    phone = models.CharField(max_length=30)
    note = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)


class Faq(models.Model):
    question = models.CharField(max_length=200)
    answer = models.TextField()
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']


class LegalText(models.Model):
    key = models.SlugField(unique=True)
    title = models.CharField(max_length=120)
    body = models.TextField()


class Notice(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notices')
    title = models.CharField(max_length=120)
    body = models.TextField()
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class FeatureFlag(models.Model):
    key = models.CharField(max_length=60)
    value = models.CharField(max_length=40, blank=True)
    scope_type = models.CharField(max_length=10, default='global')  # global | city | segment
    scope_value = models.CharField(max_length=30, blank=True, default='')

    class Meta:
        unique_together = [('key', 'scope_type', 'scope_value')]
