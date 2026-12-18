from django import forms

from . import guard
from .constants import LANGS
from .models import Amenity, City, ProviderProfile, Service, Venue, Zone


class ProviderProfileForm(forms.ModelForm):
    languages = forms.MultipleChoiceField(choices=[(l, l) for l in LANGS], required=False, widget=forms.CheckboxSelectMultiple, label='Idiomas (opcional)')
    services = forms.ModelMultipleChoiceField(queryset=Service.objects.filter(active=True), required=False, widget=forms.CheckboxSelectMultiple, label='Serviços oferecidos')
    city = forms.ModelChoiceField(queryset=City.objects.filter(active=True), label='Cidade')
    zone = forms.ModelChoiceField(queryset=Zone.objects.filter(active=True), label='Zona / bairro')

    class Meta:
        model = ProviderProfile
        fields = ['display_name', 'city', 'zone', 'bio', 'limits', 'services', 'languages', 'height_cm', 'who_can_contact', 'show_age', 'show_contact', 'contact_phone']
        labels = {'display_name': 'Nome de exibição', 'bio': 'Descrição', 'limits': 'Limites (o que não faz)', 'height_cm': 'Altura em cm (opcional)',
                  'who_can_contact': 'Quem me pode contactar', 'show_age': 'Mostrar a minha idade no perfil (a data de nascimento nunca é pública)',
                  'show_contact': 'Mostrar telemóvel/WhatsApp no perfil (por defeito só o chat interno)', 'contact_phone': 'Telemóvel/WhatsApp para contacto'}
        widgets = {'bio': forms.Textarea(attrs={'maxlength': 1500}), 'limits': forms.Textarea(attrs={'maxlength': 800}),
                   'who_can_contact': forms.Select(choices=[('all', 'Qualquer cliente'), ('verified', 'Só clientes verificados')])}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        if self.instance and self.instance.pk:
            self.initial['languages'] = self.instance.language_list
        self.fields['height_cm'].required = False

    def clean_height_cm(self):
        h = self.cleaned_data.get('height_cm')
        if h and not 120 <= h <= 230:
            raise forms.ValidationError('Altura inválida.')
        return h

    def clean(self):
        d = super().clean()
        city, zone = d.get('city'), d.get('zone')
        if city and zone and zone.city_id != city.pk:
            self.add_error('zone', 'A zona não pertence à cidade escolhida.')
        for f in ('bio', 'limits', 'display_name'):
            if d.get(f) and guard.mentions_minor(d[f]):
                self.add_error(f, 'Conteúdo não permitido. A plataforma é exclusivamente para adultos.')
        return d

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.languages = ','.join(self.cleaned_data.get('languages', []))
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class VenueForm(forms.ModelForm):
    amenities = forms.ModelMultipleChoiceField(queryset=Amenity.objects.filter(active=True), required=False, widget=forms.CheckboxSelectMultiple, label='Comodidades')
    city = forms.ModelChoiceField(queryset=City.objects.filter(active=True), label='Cidade')
    zone = forms.ModelChoiceField(queryset=Zone.objects.filter(active=True), label='Bairro / zona')

    class Meta:
        model = Venue
        fields = ['name', 'responsible_name', 'nuit', 'description', 'city', 'zone', 'address', 'lat', 'lng', 'price_mzn', 'room_type',
                  'amenities', 'rules', 'opening_hours', 'access_policy', 'phone', 'whatsapp', 'email']
        labels = {'name': 'Nome do estabelecimento', 'responsible_name': 'Nome do responsável', 'nuit': 'NUIT', 'description': 'Descrição', 'address': 'Morada exata',
                  'lat': 'Latitude (pin do mapa)', 'lng': 'Longitude', 'price_mzn': 'Preço (MT)', 'room_type': 'Tipo de quarto', 'rules': 'Regras da casa',
                  'opening_hours': 'Horário de funcionamento', 'access_policy': 'Política de acesso (ex.: registo de hóspedes conforme a lei)', 'phone': 'Telefone',
                  'whatsapp': 'WhatsApp', 'email': 'Email'}
        widgets = {'description': forms.Textarea(attrs={'maxlength': 1500}), 'rules': forms.Textarea(attrs={'maxlength': 1000})}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in ('lat', 'lng', 'nuit', 'description', 'room_type', 'rules', 'opening_hours', 'access_policy', 'phone', 'whatsapp', 'email'):
            self.fields[f].required = False
        self.fields['lat'].widget.attrs['step'] = 'any'
        self.fields['lng'].widget.attrs['step'] = 'any'

    def clean(self):
        d = super().clean()
        city, zone = d.get('city'), d.get('zone')
        if city and zone and zone.city_id != city.pk:
            self.add_error('zone', 'A zona não pertence à cidade escolhida.')
        return d
