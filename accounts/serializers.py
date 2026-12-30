from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from inventory.models import Shop

User = get_user_model()


class ProfileSerializer(serializers.ModelSerializer):
    shop = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'first_name', 'last_name', 'shop')
        read_only_fields = fields

    def get_shop(self, obj):
        try:
            shop = obj.shop
        except ObjectDoesNotExist:
            return None
        return {'id': shop.id, 'name': shop.name}


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})
    shop_name = serializers.CharField(
        max_length=100, required=False, allow_blank=True, write_only=True
    )

    class Meta:
        model = User
        fields = ('username', 'password', 'email', 'first_name', 'last_name', 'shop_name')

    def validate_shop_name(self, value):
        return value.strip()

    def validate(self, attrs):
        password = attrs.get('password')
        candidate_user = User(
            username=attrs.get('username', ''),
            email=attrs.get('email', ''),
            first_name=attrs.get('first_name', ''),
            last_name=attrs.get('last_name', ''),
        )
        try:
            password_validation.validate_password(password, user=candidate_user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({'password': list(exc.messages)})
        return attrs

    def create(self, validated_data):
        shop_name = validated_data.pop('shop_name', '')
        password = validated_data.pop('password')
        with transaction.atomic():
            user = User.objects.create_user(password=password, **validated_data)
            if shop_name:
                Shop.objects.create(owner=user, name=shop_name)
        return user


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(write_only=True)

    def validate_refresh(self, value):
        try:
            token = RefreshToken(value)
        except TokenError as exc:
            raise serializers.ValidationError(str(exc))
        request = self.context.get('request')
        if request is not None:
            token_user_id = token.get(api_settings.USER_ID_CLAIM)
            if str(token_user_id) != str(request.user.pk):
                raise serializers.ValidationError('Refresh token does not belong to this user.')
        self.token = token
        return value

    def save(self, **kwargs):
        self.token.blacklist()
