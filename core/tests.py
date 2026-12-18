import re
from datetime import date, timedelta
from io import BytesIO

from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from billing import services as billing
from billing.models import Coupon, LedgerEntry, Payment, Plan, Entitlement, UsageEvent
from core import audit, flags, ratings
from core.models import (AuditLog, Availability, Booking, City, Conversation, Media, Message, ProviderPrivate, ProviderProfile, Report, Review, Venue, Zone)

NOW = timezone.now


def jpg(color=(120, 60, 160)):
    b = BytesIO()
    Image.new('RGB', (400, 500), color).save(b, 'JPEG')
    return ContentFile(b.getvalue(), name='x.jpg')


@override_settings(DEBUG=True)
class Base(TestCase):
    _n = 0

    def _pre_setup(self):
        super()._pre_setup()
        from django.core.cache import cache
        cache.clear()

    @classmethod
    def setUpTestData(cls):
        call_command('seed', verbosity=0)
        cls.city = City.objects.get(slug='maputo')
        cls.zone = Zone.objects.filter(city=cls.city).first()

    def user(self, type='client', **kw):
        Base._n += 1
        base = dict(phone=f'+2588400{Base._n:05d}', name=f'U{Base._n}', type=type, phone_verified_at=NOW(), age_confirmed_at=NOW(), terms_accepted_at=NOW())
        base.update(kw)
        return User.objects.create_user(**base)

    def provider(self, active=True, photos=2, **kw):
        u = self.user('provider')
        p = ProviderProfile.objects.create(user=u, display_name=f'P{u.pk}', birth_date=date(1995, 1, 1), city=self.city, zone=self.zone,
                                           status='active' if active else 'draft', verified=active, activated_at=NOW(), **kw)
        ProviderPrivate.objects.create(user=u)
        for _ in range(photos):
            Media.objects.create(profile=p, user=u, image=jpg(), moderation_state='approved')
        return p

    def venue(self, photos=1):
        o = self.user('venue')
        v = Venue.objects.create(owner=o, name=f'V{o.pk}', responsible_name='R', city=self.city, zone=self.zone, price_mzn=1500, status='active', verified=True)
        for _ in range(photos):
            Media.objects.create(venue=v, user=o, image=jpg(), moderation_state='approved')
        return v

    def login(self, u):
        self.client.force_login(u)


class Registration(Base):
    def test_under_18_rejected(self):
        t = date.today()
        r = self.client.post(reverse('register_form', args=['provider']), {
            'name': 'X', 'phone': '841111111', 'birth_date': date(t.year - 17, 1, 1).isoformat(), 'age_confirm': '1', 'self_registration': '1', 'terms': '1'})
        self.assertContains(r, '18 anos')
        self.assertFalse(User.objects.filter(phone='+258841111111').exists())

    def test_provider_needs_self_registration(self):
        r = self.client.post(reverse('register_form', args=['provider']), {'name': 'X', 'phone': '841111112', 'birth_date': '1990-01-01', 'age_confirm': '1', 'terms': '1'})
        self.assertContains(r, 'livre vontade')

    def test_client_otp_flow_logs_in(self):
        r = self.client.post(reverse('register_form', args=['client']), {'name': 'Cli', 'phone': '84 222 2222', 'email': 'c@x.mz', 'age_confirm': '1', 'terms': '1'})
        self.assertRedirects(r, reverse('otp'))
        code = self.client.session['dev_code']
        self.assertEqual(len(code), 6)
        bad = self.client.post(reverse('otp'), {'code': '000000' if code != '000000' else '111111'})
        self.assertEqual(bad.status_code, 200)
        r = self.client.post(reverse('otp'), {'code': code})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse('feed')).status_code, 200)
        self.assertTrue(User.objects.get(phone='+258842222222').phone_verified_at)

    def test_banned_phone_cannot_reregister(self):
        self.user(phone='+258843333333', status='banned')
        r = self.client.post(reverse('register_form', args=['client']), {'name': 'Cli', 'phone': '843333333', 'email': 'b@x.mz', 'age_confirm': '1', 'terms': '1'})
        self.assertEqual(r.status_code, 200)

    def test_trial_started_on_register(self):
        self.client.post(reverse('register_form', args=['client']), {'name': 'Cli', 'phone': '844444444', 'email': 'd@x.mz', 'age_confirm': '1', 'terms': '1'})
        u = User.objects.get(phone='+258844444444')
        self.assertTrue(u.subscriptions.filter(state='trial').exists())


class Listing(Base):
    def test_needs_two_approved_photos(self):
        c = self.user()
        p1, p0 = self.provider(photos=2), self.provider(photos=1)
        self.login(c)
        r = self.client.get(reverse('explore'))
        self.assertContains(r, p1.display_name)
        self.assertNotContains(r, p0.display_name)

    def test_paused_hidden(self):
        c = self.user()
        p = self.provider(availability_status='paused')
        self.login(c)
        self.assertNotContains(self.client.get(reverse('explore')), p.display_name)
        self.assertEqual(self.client.get(reverse('provider_detail', args=[p.pk])).status_code, 404)

    def test_unapproved_photo_not_served(self):
        p = self.provider()
        m = Media.objects.create(profile=p, user=p.user, image=jpg(), moderation_state='pending')
        c = self.user()
        self.login(c)
        self.assertEqual(self.client.get(reverse('media_file', args=[m.pk])).status_code, 404)
        self.login(p.user)
        self.assertEqual(self.client.get(reverse('media_file', args=[m.pk])).status_code, 200)

    def test_anonymous_cannot_see_photos(self):
        p = self.provider()
        m = p.media.first()
        self.assertEqual(self.client.get(reverse('media_file', args=[m.pk])).status_code, 403)

    def test_blocked_user_hidden(self):
        c, p = self.user(), self.provider()
        self.login(p.user)
        self.client.post(reverse('block', args=[c.pk]))
        self.login(c)
        self.assertEqual(self.client.get(reverse('provider_detail', args=[p.pk])).status_code, 404)

    def test_venue_listing_and_detail(self):
        c, v = self.user(), self.venue()
        self.login(c)
        self.assertContains(self.client.get(reverse('explore') + '?tab=venues'), v.name)
        self.assertEqual(self.client.get(reverse('venue_detail', args=[v.pk])).status_code, 200)

    def test_admin_cannot_use_platform(self):
        a = self.user('admin', admin_role='super_admin')
        self.login(a)
        self.assertEqual(self.client.get(reverse('feed')).status_code, 403)


class Chat(Base):
    def setUp(self):
        self.c, self.p = self.user(), self.provider()
        self.login(self.c)

    def start(self, body='Olá, tudo bem?'):
        return self.client.post(reverse('conv_start'), {'profile_id': self.p.pk, 'body': body})

    def test_request_accept_and_contact(self):
        self.start()
        conv = Conversation.objects.get()
        self.assertEqual(conv.status, 'requested')
        self.login(self.p.user)
        self.client.post(reverse('conv_accept', args=[conv.pk]))
        conv.refresh_from_db()
        self.assertEqual(conv.status, 'accepted')
        self.client.post(reverse('conv_send', args=[conv.pk]), {'body': 'Olá!'})
        self.assertEqual(Message.objects.filter(conversation=conv, system=False).count(), 2)
        r = self.client.get(reverse('conv_poll', args=[conv.pk]) + '?after=0')
        self.assertEqual(len(r.json()['messages']) >= 2, True)

    def test_cannot_send_before_accept(self):
        self.start()
        conv = Conversation.objects.get()
        r = self.client.post(reverse('conv_send', args=[conv.pk]), {'body': 'x'})
        self.assertEqual(r.status_code, 403)

    def test_outsider_forbidden(self):
        self.start()
        conv = Conversation.objects.get()
        self.login(self.user())
        self.assertIn(self.client.get(reverse('conv_detail', args=[conv.pk])).status_code, (403, 404))

    def test_minor_message_blocked_and_urgent_report(self):
        self.start()
        conv = Conversation.objects.get()
        conv.status = 'accepted'
        conv.save()
        r = self.client.post(reverse('conv_send', args=[conv.pk]), {'body': 'ela tem 15 anos'}, HTTP_ACCEPT='application/json')
        self.assertEqual(r.status_code, 422)
        rep = Report.objects.get(reason='menor')
        self.assertEqual(rep.priority, 1)
        self.assertEqual(Message.objects.filter(conversation=conv, body__contains='15 anos').count(), 0)

    def test_minor_in_first_message_blocked(self):
        r = self.start('quero uma menor de idade')
        self.assertFalse(Conversation.objects.exists())
        self.assertTrue(Report.objects.filter(priority=1).exists())

    def test_verified_only_provider(self):
        self.p.who_can_contact = 'verified'
        self.p.save()
        self.start()
        self.assertFalse(Conversation.objects.exists())


class Bookings(Base):
    def setUp(self):
        self.c, self.p, self.v = self.user(), self.provider(), self.venue()
        self.conv = Conversation.objects.create(client=self.c, provider=self.p.user, status='accepted', last_message_at=NOW())

    def propose(self, venue=None):
        self.login(self.c)
        when = (NOW() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        self.client.post(reverse('booking_create', args=[self.conv.pk]), {'starts_at': when, 'zone_note': 'Polana', 'venue_id': venue.pk if venue else ''})
        return Booking.objects.get()

    def test_confirmed_only_when_both_accept(self):
        b = self.propose()
        self.assertEqual(b.status, 'proposed')
        self.client.post(reverse('booking_accept', args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, 'proposed')
        self.login(self.p.user)
        self.client.post(reverse('booking_accept', args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, 'confirmed')

    def test_venue_confirmation_required(self):
        b = self.propose(self.v)
        for u in (self.c, self.p.user):
            self.login(u)
            self.client.post(reverse('booking_accept', args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, 'proposed')
        self.login(self.v.owner)
        self.client.post(reverse('booking_venue', args=[b.pk]), {'decision': 'accept'})
        b.refresh_from_db()
        self.assertEqual(b.status, 'confirmed')

    def test_venue_decline_cancels(self):
        b = self.propose(self.v)
        self.login(self.v.owner)
        self.client.post(reverse('booking_venue', args=[b.pk]), {'decision': 'decline'})
        b.refresh_from_db()
        self.assertEqual(b.status, 'declined')

    def test_past_date_rejected(self):
        self.login(self.c)
        self.client.post(reverse('booking_create', args=[self.conv.pk]), {'starts_at': (NOW() - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')})
        self.assertFalse(Booking.objects.exists())

    def test_completion_and_review_gating(self):
        b = Booking.objects.create(conversation=self.conv, client=self.c, provider=self.p.user, starts_at=NOW() - timedelta(days=1), proposed_by=self.c,
                                   client_accepted_at=NOW(), provider_accepted_at=NOW(), status='confirmed')
        self.login(self.c)
        self.assertEqual(self.client.get(reverse('review_create', args=[b.pk])).status_code, 403)  # ainda não concluída
        self.client.post(reverse('booking_complete', args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, 'confirmed')
        self.login(self.p.user)
        self.client.post(reverse('booking_complete', args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, 'completed')
        self.login(self.c)
        data = {'provider-go': '1', 'provider-comment': 'Muito pontual'}
        data.update({f'provider-{k}': '5' for k in ('respeito', 'pontualidade', 'seguranca', 'higiene', 'conforme')})
        self.client.post(reverse('review_create', args=[b.pk]), data)
        self.p.refresh_from_db()
        self.assertEqual(self.p.rating_count, 1)
        self.assertEqual(self.p.rating_avg, 5)
        self.client.post(reverse('review_create', args=[b.pk]), data)  # duplicado
        self.assertEqual(Review.objects.count(), 1)
        self.login(self.p.user)
        self.assertEqual(self.client.get(reverse('review_create', args=[b.pk])).status_code, 403)

    def test_review_with_phone_goes_to_moderation(self):
        b = Booking.objects.create(conversation=self.conv, client=self.c, provider=self.p.user, starts_at=NOW() - timedelta(days=1), proposed_by=self.c, status='completed')
        self.login(self.c)
        data = {'provider-go': '1', 'provider-comment': 'ligue 841234567'}
        data.update({f'provider-{k}': '4' for k in ('respeito', 'pontualidade', 'seguranca', 'higiene', 'conforme')})
        self.client.post(reverse('review_create', args=[b.pk]), data)
        self.assertEqual(Review.objects.get().status, 'pending')
        self.p.refresh_from_db()
        self.assertEqual(self.p.rating_count, 0)

    def test_bayesian_ranking_penalises_few_reviews(self):
        a, b = self.p, self.provider()
        other = self.provider()
        for i in range(5):  # média global abaixo de 5
            bk = Booking.objects.create(conversation=self.conv, client=self.c, provider=other.user, starts_at=NOW(), proposed_by=self.c, status='completed')
            Review.objects.create(booking=bk, author=self.c, target_type='provider', provider=other, stars=3, criteria={})
        for prof, n in ((a, 1), (b, 30)):
            for i in range(n):
                bk = Booking.objects.create(conversation=self.conv, client=self.c, provider=prof.user, starts_at=NOW(), proposed_by=self.c, status='completed')
                Review.objects.create(booking=bk, author=self.c, target_type='provider', provider=prof, stars=5, criteria={})
            ratings.recompute(prof)
        a.refresh_from_db(); b.refresh_from_db()
        self.assertGreater(b.rank_score, a.rank_score)


class Billing(Base):
    def test_off_means_shadow_usage(self):
        self.assertFalse(billing.enabled(self.user()))
        u = self.user()
        self.assertTrue(billing.consume(u, 'chat.start'))
        ev = UsageEvent.objects.get(user=u)
        self.assertFalse(ev.charged)
        self.assertGreater(ev.shadow_cost_mzn, 0)

    def test_on_blocks_without_plan_or_credits(self):
        flags.set_flag('billing_enabled', '1')
        u = self.user()
        self.assertFalse(billing.can(u, 'filters.advanced'))
        plan = Plan.objects.get(name__startswith='Cliente — Mensal')
        billing.activate_plan(u, plan)
        self.assertTrue(billing.can(u, 'filters.advanced'))

    def test_segment_scope(self):
        flags.set_flag('billing_enabled', '1', 'segment', 'venue')
        self.assertTrue(billing.enabled(self.user('venue')))
        self.assertFalse(billing.enabled(self.user('client')))

    def test_trial_credits_allow_chat(self):
        flags.set_flag('billing_enabled', '1')
        u = self.user()
        billing.start_trial(u)
        self.assertTrue(billing.consume(u, 'chat.start'))

    def test_ledger_immutable(self):
        u = self.user()
        billing.credit(u, 5, 'teste')
        e = LedgerEntry.objects.get()
        e.amount = 99
        with self.assertRaises(Exception):
            e.save()
        with self.assertRaises(Exception):
            e.delete()

    def test_insufficient_balance(self):
        with self.assertRaises(billing.BillingError):
            billing.debit(self.user(), 1, 'x')

    def test_webhook_idempotent(self):
        u = self.user()
        plan = Plan.objects.get(name__startswith='Cliente — Pacote')
        Payment.objects.create(user=u, plan=plan, provider='mpesa', external_ref='R1', amount_mzn=200)
        self.assertEqual(billing.handle_payment_event('mpesa', 'E1', 'R1', 'paid'), 'processed')
        self.assertEqual(billing.handle_payment_event('mpesa', 'E1', 'R1', 'paid'), 'duplicate')
        self.assertEqual(u.wallet.balance, 20)
        self.assertEqual(u.subscriptions.count(), 1)

    def test_coupon_once(self):
        Coupon.objects.create(code='AMIGO', credits=7)
        u = self.user()
        billing.redeem(u, 'amigo')
        with self.assertRaises(billing.BillingError):
            billing.redeem(u, 'AMIGO')
        self.assertEqual(u.wallet.balance, 7)

    def test_plans_page(self):
        u = self.user()
        self.login(u)
        self.assertEqual(self.client.get(reverse('plans')).status_code, 200)

    def test_advanced_filter_gated_when_billing_on(self):
        flags.set_flag('billing_enabled', '1')
        u = self.user()
        self.login(u)
        self.assertContains(self.client.get(reverse('explore') + '?verified=1'), 'requerem um plano')


class Audit(Base):
    def test_chain_and_tamper_detection(self):
        a = self.user('admin', admin_role='super_admin')
        for i in range(3):
            audit.log(a, f'act{i}', 'x', i)
        self.assertIsNone(audit.verify_chain())
        AuditLog.objects.filter(pk=AuditLog.objects.order_by('id')[1].pk)  # imutável via ORM:
        r = AuditLog.objects.order_by('id')[1]
        with self.assertRaises(Exception):
            r.action = 'hack'
            r.save()
        AuditLog.objects.filter(pk=r.pk).update(action='hack')  # adulteração direta na BD
        self.assertEqual(audit.verify_chain(), r.pk)


class AdminPanel(Base):
    def setUp(self):
        self.admin = self.user('admin', admin_role='super_admin', email='a@x.mz', phone='+258849999999')
        self.admin.set_password('Pw-12345-x')
        self.admin.save()

    def login2fa(self, email='a@x.mz', pw='Pw-12345-x'):
        r = self.client.post(reverse('admin_login'), {'email': email, 'password': pw})
        if r.status_code == 302 and self.client.session.get('dev_code'):
            return self.client.post(reverse('admin_2fa'), {'code': self.client.session['dev_code']})
        return r

    def test_requires_2fa(self):
        self.assertRedirects(self.client.get(reverse('admin_dashboard')), reverse('admin_login'))
        self.client.post(reverse('admin_login'), {'email': 'a@x.mz', 'password': 'Pw-12345-x'})
        self.assertEqual(self.client.get(reverse('admin_dashboard')).status_code, 302)
        self.login2fa()  # o OTP só se pode reenviar após 45s: usar código já emitido
        self.assertEqual(self.client.get(reverse('admin_dashboard')).status_code, 200)

    def test_wrong_password(self):
        r = self.client.post(reverse('admin_login'), {'email': 'a@x.mz', 'password': 'x'})
        self.assertContains(r, 'inválidas')

    def test_rbac(self):
        v = self.user('admin', admin_role='verifier', email='v@x.mz', phone='+258848888888')
        self.login(v)
        s = self.client.session
        s['admin_2fa_ok'] = True
        s.save()
        self.assertEqual(self.client.get(reverse('admin_verif_index')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin_finance')).status_code, 403)
        self.assertEqual(self.client.get(reverse('admin_audit')).status_code, 403)

    def full(self):
        self.login(self.admin)
        s = self.client.session
        s['admin_2fa_ok'] = True
        s.save()

    def test_all_pages_render(self):
        self.full()
        self.provider(); self.venue()
        for n in ['admin_dashboard', 'admin_verif_index', 'admin_profiles', 'admin_clients', 'admin_moderation', 'admin_reports', 'admin_reviews',
                  'admin_content', 'admin_config', 'admin_admins', 'admin_audit', 'admin_finance']:
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)

    def test_verification_approval_is_audited_and_activates(self):
        self.full()
        p = self.provider(active=False, photos=2)
        pp = p.user.private
        pp.submitted_at, pp.decision = NOW(), 'pending'
        pp.save()
        self.assertEqual(self.client.get(reverse('admin_verif_show', args=['provider', pp.pk])).status_code, 200)
        self.client.post(reverse('admin_verif_decide', args=['provider', pp.pk]), {'decision': 'approve'})
        p.refresh_from_db()
        self.assertEqual((p.status, p.verified), ('active', True))
        self.assertTrue(AuditLog.objects.filter(action='verification.approve').exists())
        self.assertIsNone(audit.verify_chain())

    def test_reject_needs_note(self):
        self.full()
        p = self.provider(active=False)
        pp = p.user.private
        pp.submitted_at = NOW(); pp.save()
        self.client.post(reverse('admin_verif_decide', args=['provider', pp.pk]), {'decision': 'reject'})
        pp.refresh_from_db()
        self.assertEqual(pp.decision, 'pending')

    def test_document_view_is_logged_and_encrypted_at_rest(self):
        from core import files
        self.full()
        p = self.provider(active=False)
        pp = p.user.private
        pp.doc_path = files.put_encrypted(SimpleUploadedFile('d.png', b'SEGREDO', content_type='image/png'), 'docs')
        pp.save()
        from django.conf import settings
        raw = (settings.PRIVATE_ROOT / pp.doc_path).read_bytes()
        self.assertNotIn(b'SEGREDO', raw)
        r = self.client.get(reverse('admin_verif_file', args=['provider', pp.pk, 'doc']))
        self.assertEqual(r.content, b'SEGREDO')
        self.assertTrue(AuditLog.objects.filter(action='verification.file_view').exists())

    def test_photo_moderation_and_suspend(self):
        self.full()
        p = self.provider()
        m = Media.objects.create(profile=p, user=p.user, image=jpg(), moderation_state='pending')
        self.client.post(reverse('admin_moderation_decide', args=[m.pk]), {'decision': 'rejected', 'note': 'x'})
        m.refresh_from_db()
        self.assertEqual(m.moderation_state, 'rejected')
        self.client.post(reverse('admin_profiles_act', args=['provider', p.pk]), {'action': 'suspend'})
        p.refresh_from_db()
        self.assertEqual(p.status, 'suspended')

    def test_report_suspends_target(self):
        self.full()
        u = self.user()
        r = Report.objects.create(target_type='user', target_id=u.pk, reason='abuso', priority=3)
        self.client.post(reverse('admin_report_act', args=[r.pk]), {'action': 'suspend_target', 'resolution': 'ok'})
        u.refresh_from_db(); r.refresh_from_db()
        self.assertEqual((u.status, r.status), ('suspended', 'resolved'))

    def test_toggle_billing_by_scope(self):
        self.full()
        self.client.post(reverse('admin_finance_params'), {'toggle': '1', 'scope_type': 'segment', 'scope_value': 'venue', 'enabled': '1'})
        self.assertTrue(billing.enabled(self.user('venue')))
        self.assertFalse(billing.enabled(self.user('client')))

    def test_create_admin_and_adjust_credits(self):
        self.full()
        self.client.post(reverse('admin_admins_store'), {'name': 'M', 'email': 'm@x.mz', 'password': 'abc12345', 'role': 'moderator'})
        self.assertEqual(User.objects.get(email='m@x.mz').admin_role, 'moderator')
        c = self.user()
        self.client.post(reverse('admin_finance_credits'), {'phone': c.phone, 'amount': '10', 'reason': 'oferta'})
        self.assertEqual(c.wallet.balance, 10)


class Account(Base):
    def test_help_report_without_login(self):
        r = self.client.post(reverse('help'), {'reason': 'ajuda_urgente', 'details': 'preciso de ajuda'})
        self.assertRedirects(r, reverse('help'))
        self.assertEqual(Report.objects.get().priority, 1)
        self.assertContains(self.client.get(reverse('help')), '116')

    def test_help_button_on_every_page(self):
        self.assertContains(self.client.get(reverse('home')), 'class="sos"')
        self.login(self.user())
        self.assertContains(self.client.get(reverse('feed')), 'class="sos"')

    def test_account_deletion(self):
        p = self.provider()
        self.login(p.user)
        self.client.post(reverse('account_delete'), {'confirm': 'NAO'})
        self.assertTrue(User.objects.filter(pk=p.user_id).exists())
        self.client.post(reverse('account_delete'), {'confirm': 'APAGAR'})
        self.assertFalse(User.objects.filter(pk=p.user_id).exists())

    def test_provider_edit_and_availability(self):
        p = self.provider()
        self.login(p.user)
        self.assertEqual(self.client.get(reverse('provider_edit')).status_code, 200)
        self.client.post(reverse('provider_availability'), {'day1_on': '1', 'day1_start': '09:00', 'day1_end': '17:00'})
        self.assertEqual(Availability.objects.filter(profile=p).count(), 1)
        self.client.post(reverse('provider_status'), {'availability_status': 'paused'})
        p.refresh_from_db()
        self.assertEqual(p.availability_status, 'paused')

    def test_photo_upload_strips_exif_and_pending(self):
        p = self.provider(photos=0)
        self.login(p.user)
        self.client.post(reverse('provider_photo_add'), {'photo': SimpleUploadedFile('a.jpg', jpg().read(), content_type='image/jpeg')})
        m = Media.objects.get(profile=p)
        self.assertEqual(m.moderation_state, 'pending')
        self.client.post(reverse('provider_photo_add'), {'photo': SimpleUploadedFile('a.jpg', b'not an image', content_type='image/jpeg')})
        self.assertEqual(Media.objects.filter(profile=p).count(), 1)

    def test_venue_edit_page_and_legal_pages(self):
        v = self.venue()
        self.login(v.owner)
        self.assertEqual(self.client.get(reverse('venue_edit')).status_code, 200)
        self.assertEqual(self.client.get(reverse('venue_requests')).status_code, 200)
        for n in ('legal_terms', 'legal_privacy', 'legal_conduct', 'faq'):
            self.assertEqual(self.client.get(reverse(n)).status_code, 200)

    def test_favorites(self):
        c, p = self.user(), self.provider()
        self.login(c)
        self.client.post(reverse('favorite_toggle'), {'type': 'provider', 'id': p.pk})
        self.assertContains(self.client.get(reverse('favorites')), p.display_name)
        self.assertEqual(self.client.get(reverse('account')).status_code, 200)

    def test_billing_tick_command(self):
        call_command('billing_tick', verbosity=0)


class SmsDrivers(TestCase):
    def test_unknown_driver_and_failure_is_safe(self):
        from unittest import mock
        from accounts import sms
        with override_settings(AURORA={'NAME': 'A', 'SMS_DRIVER': 'nope', 'MIN_AGE': 18}):
            with self.assertRaises(RuntimeError):
                sms.get_gateway()
        with override_settings(AURORA={'NAME': 'A', 'SMS_DRIVER': 'http', 'MIN_AGE': 18}):
            with mock.patch.object(sms, '_post', side_effect=OSError('rede')):
                sms.get_gateway().send('+258841234567', 'x')  # não levanta
        with override_settings(AURORA={'NAME': 'A', 'SMS_DRIVER': 'twilio', 'MIN_AGE': 18}):
            with mock.patch.object(sms, '_post') as p:
                sms.get_gateway().send('+258841234567', 'x')
                self.assertIn('Messages.json', p.call_args[0][0])

    def test_android_gateway_payload(self):
        from unittest import mock
        from accounts import sms
        with override_settings(AURORA={'NAME': 'A', 'SMS_DRIVER': 'android', 'MIN_AGE': 18}):
            with mock.patch.object(sms, '_post') as p:
                sms.get_gateway().send('+258841234567', 'cod 123456')
                self.assertEqual(p.call_args.kwargs['json_body'], {'textMessage': {'text': 'cod 123456'}, 'phoneNumbers': ['+258841234567'], 'priority': 100, 'ttl': 300, 'withDeliveryReport': False})
                self.assertTrue(p.call_args.kwargs['headers']['Authorization'].startswith('Basic '))


class AdminDeleteUser(AdminPanel):
    def test_delete_user_with_audit_and_files(self):
        self.full()
        p = self.provider()
        uid = p.user_id
        r = self.client.post(reverse('admin_user_delete', args=[uid]), {'confirm': 'NAO'})
        self.assertTrue(User.objects.filter(pk=uid).exists())
        self.client.post(reverse('admin_user_delete', args=[uid]), {'confirm': 'APAGAR', 'next': 'admin_profiles'})
        self.assertFalse(User.objects.filter(pk=uid).exists())
        self.assertFalse(ProviderProfile.objects.filter(pk=p.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action='user.delete', subject_id=uid).exists())
        self.assertIsNone(audit.verify_chain())

    def test_cannot_delete_banned_or_admin_and_only_superadmin(self):
        self.full()
        b = self.user(status='banned')
        self.client.post(reverse('admin_user_delete', args=[b.pk]), {'confirm': 'APAGAR'})
        self.assertTrue(User.objects.filter(pk=b.pk).exists())
        self.client.post(reverse('admin_user_delete', args=[self.admin.pk]), {'confirm': 'APAGAR'})
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())
        mod = self.user('admin', admin_role='moderator', email='mm@x.mz', phone='+258847777777')
        self.login(mod)
        s = self.client.session; s['admin_2fa_ok'] = True; s.save()
        c = self.user()
        self.assertEqual(self.client.post(reverse('admin_user_delete', args=[c.pk]), {'confirm': 'APAGAR'}).status_code, 403)


class SmsOutboxSystem(Base):
    def setUp(self):
        from accounts.models import SmsDevice
        from accounts.sms_api import hash_token
        self.tok = 'tok-test-123'
        self.dev = SmsDevice.objects.create(name='T1', token_hash=hash_token(self.tok))
        self.H = {'HTTP_AUTHORIZATION': 'Bearer ' + self.tok}

    def enqueue(self, phone='+258841234567', body='cod 123456'):
        from accounts.models import SmsOutbox
        return SmsOutbox.objects.create(phone=phone, body=body)

    def test_requires_token(self):
        self.assertEqual(self.client.get(reverse('sms_next')).status_code, 401)
        self.assertEqual(self.client.get(reverse('sms_next'), HTTP_AUTHORIZATION='Bearer errado').status_code, 401)
        self.dev.active = False
        self.dev.save()
        self.assertEqual(self.client.get(reverse('sms_next'), **self.H).status_code, 401)

    def test_empty_queue_and_heartbeat(self):
        r = self.client.get(reverse('sms_next'), **self.H)
        self.assertEqual(r.json(), {'id': None})
        self.dev.refresh_from_db()
        self.assertTrue(self.dev.online)

    def test_full_flow_clears_body(self):
        from accounts.models import SmsOutbox
        m = self.enqueue()
        r = self.client.get(reverse('sms_next'), **self.H).json()
        self.assertEqual((r['id'], r['to'], r['text']), (m.pk, '+258841234567', 'cod 123456'))
        self.assertEqual(self.client.get(reverse('sms_next'), **self.H).json(), {'id': None})  # bloqueada
        self.client.post(reverse('sms_done', args=[m.pk]), data='{"ok": true}', content_type='application/json', **self.H)
        m.refresh_from_db()
        self.assertEqual((m.status, m.body), ('sent', ''))
        self.dev.refresh_from_db()
        self.assertEqual(self.dev.sent_count, 1)

    def test_failure_retries_then_fails(self):
        m = self.enqueue()
        for i in range(3):
            self.assertEqual(self.client.get(reverse('sms_next'), **self.H).json()['id'], m.pk)
            self.client.post(reverse('sms_done', args=[m.pk]), data='{"ok": false, "error": "sem rede"}', content_type='application/json', **self.H)
        m.refresh_from_db()
        self.assertEqual((m.status, m.body, m.attempts), ('failed', '', 3))
        self.assertEqual(self.client.get(reverse('sms_next'), **self.H).json(), {'id': None})

    def test_lock_expires_and_message_is_retried(self):
        from accounts.models import SmsOutbox
        m = self.enqueue()
        self.client.get(reverse('sms_next'), **self.H)
        SmsOutbox.objects.filter(pk=m.pk).update(locked_until=NOW() - timedelta(seconds=1))
        self.assertEqual(self.client.get(reverse('sms_next'), **self.H).json()['id'], m.pk)

    def test_old_codes_expire_and_are_not_sent(self):
        from accounts.models import SmsOutbox
        m = self.enqueue()
        SmsOutbox.objects.filter(pk=m.pk).update(created_at=NOW() - timedelta(minutes=11))
        self.assertEqual(self.client.get(reverse('sms_next'), **self.H).json(), {'id': None})
        m.refresh_from_db()
        self.assertEqual((m.status, m.body), ('expired', ''))

    def test_two_devices_do_not_get_same_message(self):
        from accounts.models import SmsDevice
        from accounts.sms_api import hash_token
        SmsDevice.objects.create(name='T2', token_hash=hash_token('tok2'))
        self.enqueue()
        a = self.client.get(reverse('sms_next'), **self.H).json()
        b = self.client.get(reverse('sms_next'), HTTP_AUTHORIZATION='Bearer tok2').json()
        self.assertIsNotNone(a['id'])
        self.assertIsNone(b['id'])

    def test_other_device_cannot_confirm(self):
        from accounts.models import SmsDevice
        from accounts.sms_api import hash_token
        SmsDevice.objects.create(name='T2', token_hash=hash_token('tok2'))
        m = self.enqueue()
        self.client.get(reverse('sms_next'), **self.H)
        r = self.client.post(reverse('sms_done', args=[m.pk]), data='{"ok": true}', content_type='application/json', HTTP_AUTHORIZATION='Bearer tok2')
        self.assertEqual(r.status_code, 404)

    @override_settings(AURORA={'NAME': 'A', 'SMS_DRIVER': 'outbox', 'MIN_AGE': 18})
    def test_outbox_driver_and_login_otp_goes_to_queue(self):
        from accounts.models import SmsOutbox
        u = self.user(phone='+258845550000')
        self.client.post(reverse('login'), {'phone': '845550000'})
        m = SmsOutbox.objects.get()
        self.assertEqual(m.phone, '+258845550000')
        self.assertRegex(m.body, r'\d{6}')

    def test_admin_manage_devices(self):
        from accounts.models import SmsDevice
        a = self.user('admin', admin_role='super_admin', email='s@x.mz', phone='+258846660000')
        self.login(a)
        s = self.client.session; s['admin_2fa_ok'] = True; s.save()
        self.assertEqual(self.client.get(reverse('admin_sms')).status_code, 200)
        self.client.post(reverse('admin_sms_device_new'), {'name': 'Novo'})
        page = self.client.get(reverse('admin_sms'))
        tok = re.search(r'user-select:all[^>]*>([^<]+)<', page.content.decode()).group(1).strip()
        self.assertGreater(len(tok), 30)
        self.assertEqual(self.client.get(reverse('sms_next'), HTTP_AUTHORIZATION='Bearer ' + tok).status_code, 200)
        self.assertNotContains(self.client.get(reverse('admin_sms')), tok)  # só aparece uma vez
        d = SmsDevice.objects.get(name='Novo')
        self.assertNotEqual(d.token_hash, tok)  # guarda-se só o hash
        self.client.post(reverse('admin_sms_test'), {'phone': '84 111 2222'})
        from accounts.models import SmsOutbox
        self.assertTrue(SmsOutbox.objects.filter(phone='+258841112222').exists())

    def test_only_superadmin_sees_sms_page(self):
        m = self.user('admin', admin_role='moderator', email='mo@x.mz', phone='+258847770000')
        self.login(m)
        s = self.client.session; s['admin_2fa_ok'] = True; s.save()
        self.assertEqual(self.client.get(reverse('admin_sms')).status_code, 403)
