from django.contrib import admin

from consultations.models import ConsultationSession, SessionBillingRecord

admin.site.register(ConsultationSession)
admin.site.register(SessionBillingRecord)
