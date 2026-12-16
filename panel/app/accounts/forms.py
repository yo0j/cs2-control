from __future__ import annotations

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError

from .roles import (
    PERMISSION_CODENAMES,
    ROLE_CHOICES,
    ROLE_LABELS,
    get_user_permission_codenames,
    permissions_for_role,
)

User = get_user_model()


class StyledForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.HiddenInput)):
                continue
            existing = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = f"{existing} input".strip()


class UserCreateForm(StyledForm):
    username = forms.CharField(
        label="Логин",
        max_length=150,
        validators=[UnicodeUsernameValidator()],
        widget=forms.TextInput(attrs={"autocomplete": "off", "autofocus": True, "placeholder": "например, teammate"}),
    )
    first_name = forms.CharField(label="Имя", max_length=150, required=False)
    last_name = forms.CharField(label="Фамилия", max_length=150, required=False)
    email = forms.EmailField(label="Email", required=False)
    role = forms.ChoiceField(
        label="Роль",
        choices=ROLE_CHOICES,
        initial="viewer",
        widget=forms.Select(attrs={"id": "id_role"}),
    )
    permissions = forms.MultipleChoiceField(
        label="Права",
        choices=[(c, c) for c in PERMISSION_CODENAMES],
        required=False,
    )
    password = forms.CharField(
        label="Временный пароль",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "id": "id_password"}),
        help_text="Пользователь обязан сменить его при первом входе.",
    )
    password_confirm = forms.CharField(
        label="Повторите пароль",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_username(self):
        username = (self.cleaned_data["username"] or "").strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("Пользователь с таким логином уже существует.")
        return username

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("password_confirm")
        if password and confirm and password != confirm:
            self.add_error("password_confirm", "Пароли не совпадают.")
        if password:
            try:
                validate_password(password, user=User(username=cleaned.get("username", "")))
            except ValidationError as exc:
                self.add_error("password", exc)
        role = cleaned.get("role") or "viewer"
        if role != "custom":
            cleaned["effective_permissions"] = permissions_for_role(role)
        else:
            cleaned["effective_permissions"] = list(cleaned.get("permissions") or [])
        return cleaned


class UserEditForm(StyledForm):
    first_name = forms.CharField(label="Имя", max_length=150, required=False)
    last_name = forms.CharField(label="Фамилия", max_length=150, required=False)
    email = forms.EmailField(label="Email", required=False)
    role = forms.ChoiceField(
        label="Роль",
        choices=ROLE_CHOICES,
        widget=forms.Select(attrs={"id": "id_role"}),
    )
    permissions = forms.MultipleChoiceField(
        label="Права",
        choices=[(c, c) for c in PERMISSION_CODENAMES],
        required=False,
    )
    is_active = forms.BooleanField(label="Активен", required=False)
    new_password = forms.CharField(
        label="Новый временный пароль",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "id": "id_password"}),
        help_text="Оставь пустым, чтобы не менять. После смены пользователь должен задать свой пароль.",
    )
    new_password_confirm = forms.CharField(
        label="Повторите новый пароль",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    reset_totp = forms.BooleanField(
        label="Сбросить 2FA (TOTP)",
        required=False,
        help_text="Пользователь сможет заново подключить приложение-аутентификатор.",
    )

    def __init__(self, *args, target_user=None, actor=None, **kwargs):
        self.target_user = target_user
        self.actor = actor
        super().__init__(*args, **kwargs)
        if target_user is not None and not self.is_bound:
            self.initial.update(
                {
                    "first_name": target_user.first_name,
                    "last_name": target_user.last_name,
                    "email": target_user.email,
                    "role": "admin" if target_user.is_superuser else target_user.role,
                    "permissions": get_user_permission_codenames(target_user),
                    "is_active": target_user.is_active,
                    "reset_totp": False,
                }
            )

    def clean(self):
        cleaned = super().clean()
        target = self.target_user
        actor = self.actor
        password = cleaned.get("new_password")
        confirm = cleaned.get("new_password_confirm")
        if password or confirm:
            if password != confirm:
                self.add_error("new_password_confirm", "Пароли не совпадают.")
            elif password:
                try:
                    validate_password(password, user=target or User(username=cleaned.get("username", "")))
                except ValidationError as exc:
                    self.add_error("new_password", exc)

        role = cleaned.get("role") or "viewer"
        if target is not None and target.is_superuser:
            role = "admin"
            cleaned["is_active"] = True
            effective = list(PERMISSION_CODENAMES)
        elif role != "custom":
            effective = permissions_for_role(role)
        else:
            effective = list(cleaned.get("permissions") or [])

        if target is not None and actor is not None and target.pk == actor.pk:
            if not cleaned.get("is_active"):
                self.add_error("is_active", "Нельзя деактивировать свою учётную запись.")
            if "manage_users" not in effective and not target.is_superuser:
                self.add_error("permissions", "Нельзя снять у себя право «Пользователи и права».")

        cleaned["effective_role"] = role
        cleaned["effective_permissions"] = effective
        return cleaned

    def permission_options(self):
        selected = set()
        if self.is_bound:
            selected = set(self.data.getlist("permissions"))
        else:
            selected = set(self.initial.get("permissions") or [])
        return [(c, c in selected) for c in PERMISSION_CODENAMES]


class PanelPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            existing = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = f"{existing} input".strip()


class TOTPCodeForm(StyledForm):
    code = forms.CharField(
        label="Код из приложения",
        max_length=10,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "placeholder": "123456", "autofocus": True}
        ),
    )

    def clean_code(self):
        code = "".join((self.cleaned_data.get("code") or "").split())
        if not code.isdigit():
            raise ValidationError("Код должен состоять из цифр.")
        return code


def permission_label(codename: str) -> str:
    return ROLE_LABELS.get(codename, codename)


class SetupForm(StyledForm):
    token = forms.CharField(
        label="Токен установки",
        max_length=128,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autofocus": True, "placeholder": "PANEL_SETUP_TOKEN"}),
    )
    username = forms.CharField(
        label="Логин администратора",
        max_length=150,
        validators=[UnicodeUsernameValidator()],
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "admin"}),
    )
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password_confirm = forms.CharField(
        label="Повторите пароль",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("Пользователь с таким логином уже существует.")
        return username

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("password_confirm")
        if password and confirm and password != confirm:
            self.add_error("password_confirm", "Пароли не совпадают.")
        if password:
            try:
                validate_password(password, user=User(username=cleaned.get("username", "")))
            except ValidationError as exc:
                self.add_error("password", exc)
        return cleaned
