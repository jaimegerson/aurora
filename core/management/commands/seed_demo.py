import io
import random
from datetime import date, timedelta

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone
from PIL import Image, ImageDraw

from accounts.models import User
from billing import services as billing
from core import ratings
from core.models import Amenity, Availability, City, Media, ProviderPrivate, ProviderProfile, Review, Service, Venue, Zone, Booking, Conversation

PALETTES = [((90, 42, 134), (232, 120, 160)), ((30, 90, 140), (120, 200, 190)), ((150, 60, 60), (240, 180, 110)), ((40, 100, 80), (190, 220, 120)), ((70, 60, 120), (200, 150, 230))]


def gradient(i, size=(600, 800)):
    a, b = PALETTES[i % len(PALETTES)]
    img = Image.new('RGB', size)
    d = ImageDraw.Draw(img)
    for y in range(size[1]):
        t = y / size[1]
        d.line([(0, y), (size[0], y)], fill=tuple(int(a[c] + (b[c] - a[c]) * t) for c in range(3)))
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=80)
    return ContentFile(buf.getvalue(), name=f'demo{i}.jpg')


class Command(BaseCommand):
    help = 'Dados de demonstração (imagens geradas; nenhuma pessoa real). Palavra-passe/OTP: use o código mostrado no ecrã em modo DEBUG.'

    def handle(self, *a, **k):
        call_command('seed')
        now = timezone.now()
        maputo = City.objects.get(slug='maputo')
        zones = list(Zone.objects.filter(city=maputo))
        services = list(Service.objects.all())
        mk = lambda **kw: User.objects.create_user(phone_verified_at=now, age_confirmed_at=now, terms_accepted_at=now, **kw)
        names = ['Amélia', 'Beatriz', 'Carla', 'Dulce', 'Elsa', 'Fátima']
        provs = []
        for i, n in enumerate(names):
            if User.objects.filter(phone=f'+25884100000{i}').exists():
                continue
            u = mk(phone=f'+25884100000{i}', name=n, type='provider')
            p = ProviderProfile.objects.create(user=u, display_name=n, birth_date=date(1995 - i, 3, 10), city=maputo, zone=zones[i % len(zones)],
                                               bio='Perfil de demonstração. Atenciosa, pontual e discreta.', languages='Português,Inglês', status='active', verified=True,
                                               activated_at=now - timedelta(days=i), show_age=bool(i % 2), height_cm=160 + i, limits='Sem exceções ao respeito mútuo.')
            ProviderPrivate.objects.create(user=u, legal_name=f'{n} (demo)', decision='approved')
            p.services.set(random.sample(services, 2))
            for wd in (1, 3, 5, 6):
                Availability.objects.create(profile=p, weekday=wd, start='10:00', end='20:00')
            for j in range(3):
                Media.objects.create(profile=p, user=u, image=gradient(i + j), moderation_state='approved', moderated_at=now)
            provs.append(p)
        venues = []
        for i, n in enumerate(['Casa Jacarandá', 'Guest House Polana', 'Villa Marés']):
            if Venue.objects.filter(name=n).exists():
                continue
            o = mk(phone=f'+25884200000{i}', name=f'Gestor {n}', type='venue')
            v = Venue.objects.create(owner=o, name=n, responsible_name='Gestor', nuit=f'40000000{i}', description='Alojamento de demonstração, discreto e limpo.', address=f'Rua {i + 1}, Maputo',
                                     city=maputo, zone=zones[i], price_mzn=1500 + 500 * i, room_type='Quarto duplo', lat=-25.96 - i * 0.01, lng=32.58 + i * 0.01, status='active', verified=True, phone='840000000')
            v.amenities.set(Amenity.objects.all()[: 3 + i])
            for j in range(2):
                Media.objects.create(venue=v, user=o, image=gradient(i + j + 2), moderation_state='approved', moderated_at=now)
            venues.append(v)
        if not User.objects.filter(phone='+258843000000').exists() and provs:
            c = mk(phone='+258843000000', name='Cliente Demo', type='client', verified_client=True)
            billing.start_trial(c)
            for p in provs[:3]:
                conv = Conversation.objects.create(client=c, provider=p.user, status='accepted', last_message_at=now)
                b = Booking.objects.create(conversation=conv, client=c, provider=p.user, venue=venues[0] if venues else None, starts_at=now - timedelta(days=3), proposed_by=c,
                                           client_accepted_at=now, provider_accepted_at=now, client_done_at=now, provider_done_at=now, status='completed',
                                           venue_state='confirmed' if venues else 'none')
                r = Review.objects.create(booking=b, author=c, target_type='provider', provider=p, criteria={'respeito': 5, 'pontualidade': 4, 'seguranca': 5, 'higiene': 5, 'conforme': 5}, stars=4.8, comment='Experiência respeitosa e pontual.')
                ratings.recompute(r)
        self.stdout.write(self.style.SUCCESS('Demo pronta. Cliente demo: 84 3000000 · Prestadoras: 84 1000000..5 · Admin: admin@example.com / ChangeMe-Now-123'))
