{{- define "claimmend.name" -}}{{ .Release.Name }}{{- end -}}
{{- define "claimmend.labels" -}}
app.kubernetes.io/name: claimmend
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end -}}
{{- define "claimmend.env" -}}
- {name: CLAIMMEND_PROFILE, value: {{ .Values.profile | quote }}}
- {name: CLAIMMEND_DEMO_MODE, value: {{ .Values.demoMode | quote }}}
- {name: CLAIMMEND_COOKIE_SECURE, value: {{ .Values.cookieSecure | quote }}}
- {name: CLAIMMEND_DATA_DIR, value: /srv/data}
- {name: CLAIMMEND_HIS_MODE, value: {{ .Values.his.mode | quote }}}
- {name: CLAIMMEND_HIS_FHIR_URL, value: {{ .Values.his.fhirUrl | quote }}}
- {name: CLAIMMEND_HIS_INBOX, value: /srv/data/his/outbox}
- {name: CLAIMMEND_HIS_STAGING, value: /srv/data/his/staging}
{{- if .Values.ollama.enabled }}
- {name: CLAIMMEND_OLLAMA_URL, value: "http://{{ include "claimmend.name" . }}-ollama:11434"}
- {name: CLAIMMEND_TEXT_MODEL, value: {{ .Values.ollama.textModel | quote }}}
{{- end }}
{{- if .Values.postgres.enabled }}
- name: POSTGRES_PASSWORD
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: POSTGRES_PASSWORD}}
- name: CLAIMMEND_DATABASE_URL
  value: "postgresql+psycopg://claimmend:$(POSTGRES_PASSWORD)@{{ include "claimmend.name" . }}-postgres:5432/claimmend"
{{- end }}
{{- end -}}
{{- define "claimmend.podSecurityContext" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: {{ . }}
  runAsGroup: {{ . }}
  fsGroup: {{ . }}
  seccompProfile: {type: RuntimeDefault}
{{- end -}}
{{- define "claimmend.securityContext" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: [ALL]}
{{- end -}}
