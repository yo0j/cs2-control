from __future__ import annotations

from django import forms
from django.core.exceptions import ValidationError

from .models import COLOR_RE, STEAM_ID_RE, TAG_RE, Season, Team, TeamMember

ROSTER_MAX = 7


class TeamForm(forms.Form):
    name = forms.CharField(label="Название команды", max_length=60)
    tag = forms.CharField(label="Тег", max_length=5)
    color = forms.CharField(label="Цвет", max_length=7, initial="#ff9f1c")
    contact = forms.CharField(label="Контакт капитана", max_length=120, required=False)

    def __init__(self, *args, instance: Team | None = None, **kwargs):
        self.instance = instance
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "input"
        for index in range(ROSTER_MAX):
            self.fields[f"member_steamid_{index}"] = forms.CharField(required=False, max_length=17)
            self.fields[f"member_nick_{index}"] = forms.CharField(required=False, max_length=64)
            self.fields[f"member_role_{index}"] = forms.ChoiceField(
                required=False,
                choices=[
                    ("player", "Игрок"),
                    ("captain", "Капитан"),
                ],
            )
        if not self.is_bound:
            if instance is not None:
                self.initial.update(
                    {
                        "name": instance.name,
                        "tag": instance.tag,
                        "color": instance.color,
                        "contact": instance.contact,
                    }
                )
                for index, member in enumerate(instance.members.all()[:ROSTER_MAX]):
                    self.initial[f"member_steamid_{index}"] = member.steam_id64
                    self.initial[f"member_nick_{index}"] = member.nickname
                    self.initial[f"member_role_{index}"] = member.role
            else:
                self.initial["color"] = "#ff9f1c"
                for index in range(ROSTER_MAX):
                    self.initial[f"member_role_{index}"] = "captain" if index == 0 else "player"

    def roster_rows(self) -> list[dict]:
        rows = []
        for index in range(ROSTER_MAX):
            steam_field = self[f"member_steamid_{index}"]
            nick_field = self[f"member_nick_{index}"]
            role_field = self[f"member_role_{index}"]
            role_value = role_field.value() or ("captain" if index == 0 else "player")
            rows.append(
                {
                    "index": index,
                    "steamid": steam_field,
                    "nick": nick_field,
                    "role": role_field,
                    "steamid_value": steam_field.value() or "",
                    "nick_value": nick_field.value() or "",
                    "role_value": role_value,
                    "required": index < 5,
                }
            )
        return rows

    def clean_name(self):
        name = " ".join((self.cleaned_data.get("name") or "").split())
        if len(name) < 2:
            raise ValidationError("Название команды должно быть не короче 2 символов.")
        qs = Team.objects.filter(name__iexact=name)
        if self.instance is not None and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Команда с таким названием уже существует.")
        return name

    def clean_tag(self):
        tag = (self.cleaned_data.get("tag") or "").strip()
        if not TAG_RE.fullmatch(tag):
            raise ValidationError("Тег: 2–5 символов (буквы, цифры, «_» или «-»).")
        qs = Team.objects.filter(tag__iexact=tag)
        if self.instance is not None and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Команда с таким тегом уже существует.")
        return tag

    def clean_color(self):
        color = (self.cleaned_data.get("color") or "").strip()
        if not COLOR_RE.fullmatch(color):
            raise ValidationError("Цвет должен быть в формате #RRGGBB.")
        return color.lower()

    def clean_contact(self):
        return " ".join((self.cleaned_data.get("contact") or "").split())[:120]

    def clean(self):
        cleaned = super().clean()
        members = []
        steam_indexes: dict[str, int] = {}
        index = 0
        for index in range(ROSTER_MAX):
            steamid = (cleaned.get(f"member_steamid_{index}") or "").strip()
            nick = " ".join((cleaned.get(f"member_nick_{index}") or "").split())
            role = (cleaned.get(f"member_role_{index}") or "").strip() or "player"
            if not steamid and not nick:
                continue
            if not steamid:
                self.add_error(f"member_steamid_{index}", "Укажите SteamID64.")
                continue
            if not STEAM_ID_RE.fullmatch(steamid):
                self.add_error(f"member_steamid_{index}", "SteamID64 — 17 цифр.")
                continue
            if not nick:
                self.add_error(f"member_nick_{index}", "Укажите ник.")
                continue
            if len(nick) > 64:
                self.add_error(f"member_nick_{index}", "Ник слишком длинный (до 64 символов).")
                continue
            if role not in (TeamMember.Role.CAPTAIN, TeamMember.Role.PLAYER):
                self.add_error(f"member_role_{index}", "Выберите роль: капитан или игрок.")
                continue
            if steamid in steam_indexes:
                self.add_error(f"member_steamid_{index}", "SteamID уже указан в составе.")
                continue
            steam_indexes[steamid] = index
            members.append({"steam_id64": steamid, "nickname": nick, "role": role})

        if len(members) < 5:
            self.add_error(None, f"В составе должно быть от 5 до 7 игроков (сейчас {len(members)}).")
        captains = [m for m in members if m["role"] == TeamMember.Role.CAPTAIN]
        if len(captains) != 1:
            self.add_error(None, "В команде должен быть ровно один капитан.")

        if members:
            conflicts = TeamMember.objects.filter(
                steam_id64__in=[m["steam_id64"] for m in members],
                team__status__in=[Team.Status.PENDING, Team.Status.APPROVED],
            ).select_related("team")
            if self.instance is not None and self.instance.pk:
                conflicts = conflicts.exclude(team=self.instance)
            for conflict in conflicts:
                row_index = steam_indexes.get(conflict.steam_id64)
                self.add_error(
                    f"member_steamid_{row_index}" if row_index is not None else None,
                    f"SteamID {conflict.steam_id64} уже заявлен в команде «{conflict.team.name}».",
                )

        cleaned["members"] = members
        return cleaned


class SeasonForm(forms.Form):
    name = forms.CharField(label="Название сезона", max_length=120)
    starts_at = forms.DateField(
        label="Начало",
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "input"}),
    )
    ends_at = forms.DateField(
        label="Окончание",
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "input"}),
    )
    is_active = forms.BooleanField(label="Сделать активным", required=False)

    def __init__(self, *args, instance: Season | None = None, **kwargs):
        self.instance = instance
        super().__init__(*args, **kwargs)
        self.fields["name"].widget.attrs["class"] = "input"
        if not self.is_bound and instance is not None:
            self.initial.update(
                {
                    "name": instance.name,
                    "starts_at": instance.starts_at,
                    "ends_at": instance.ends_at,
                    "is_active": instance.is_active,
                }
            )

    def clean_name(self):
        name = " ".join((self.cleaned_data.get("name") or "").split())
        if len(name) < 2:
            raise ValidationError("Укажите название сезона.")
        qs = Season.objects.filter(name__iexact=name)
        if self.instance is not None and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Сезон с таким названием уже существует.")
        return name

    def clean(self):
        cleaned = super().clean()
        starts = cleaned.get("starts_at")
        ends = cleaned.get("ends_at")
        if starts and ends and ends < starts:
            self.add_error("ends_at", "Дата окончания не может быть раньше даты начала.")
        return cleaned


class MatchEditForm(forms.Form):
    season = forms.ModelChoiceField(
        label="Сезон",
        queryset=Season.objects.all(),
        required=False,
        empty_label="Без сезона",
    )
    team1 = forms.ModelChoiceField(
        label="Команда 1",
        queryset=Team.objects.all().order_by("name"),
        required=False,
        empty_label="Не привязана",
    )
    team2 = forms.ModelChoiceField(
        label="Команда 2",
        queryset=Team.objects.all().order_by("name"),
        required=False,
        empty_label="Не привязана",
    )
    team1_score = forms.IntegerField(label="Счёт команды 1", min_value=0, max_value=999)
    team2_score = forms.IntegerField(label="Счёт команды 2", min_value=0, max_value=999)
    winner_side = forms.TypedChoiceField(
        label="Победитель",
        choices=[
            (0, "Не определён (вне зачёта)"),
            (1, "Команда 1"),
            (2, "Команда 2"),
        ],
        coerce=int,
    )
    in_standings = forms.BooleanField(label="Учитывать в таблице сезона", required=False)
    match_type = forms.ChoiceField(label="Тип матча", choices=[])
    format = forms.ChoiceField(label="Формат", choices=[])
    admin_note = forms.CharField(label="Комментарий к правке", max_length=200, required=False)

    def __init__(self, *args, instance: Match | None = None, **kwargs):
        from .models import Match

        self.instance = instance
        super().__init__(*args, **kwargs)
        self.fields["match_type"].choices = Match.MatchType.choices
        self.fields["format"].choices = Match.MatchFormat.choices
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                continue
            field.widget.attrs["class"] = "input"
        if not self.is_bound and instance is not None:
            self.initial.update(
                {
                    "season": instance.season_id,
                    "team1": instance.team1_id,
                    "team2": instance.team2_id,
                    "team1_score": instance.team1_score,
                    "team2_score": instance.team2_score,
                    "winner_side": instance.winner_side,
                    "in_standings": instance.in_standings,
                    "match_type": instance.match_type,
                    "format": instance.format,
                    "admin_note": "",
                }
            )

    def clean(self):
        cleaned = super().clean()
        team1 = cleaned.get("team1")
        team2 = cleaned.get("team2")
        if team1 and team2 and team1.pk == team2.pk:
            self.add_error("team2", "Команда 1 и Команда 2 должны быть разными.")
        if cleaned.get("in_standings"):
            if not team1 or not team2:
                self.add_error("in_standings", "Для зачёта нужно выбрать обе команды.")
            if cleaned.get("winner_side") not in (1, 2):
                self.add_error("winner_side", "Для зачёта должен быть указан победитель.")
            if not cleaned.get("season"):
                self.add_error("in_standings", "Для зачёта нужно выбрать сезон.")
        return cleaned
