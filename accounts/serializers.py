from rest_framework import serializers

from accounts.models import User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'role', 'per_minute_rate')
        read_only_fields = fields


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=6)
    role = serializers.ChoiceField(choices=User.Role.choices, default=User.Role.USER)

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'password', 'role', 'per_minute_rate')
        read_only_fields = ('id',)

    def validate(self, attrs):
        role = attrs.get('role', User.Role.USER)
        rate = attrs.get('per_minute_rate')
        if role == User.Role.USER and rate is not None:
            raise serializers.ValidationError(
                {'per_minute_rate': 'Only providers may specify a per_minute_rate.'}
            )
        return attrs

    def create(self, validated_data):
        password = validated_data.pop('password')
        return User.objects.create_user(password=password, **validated_data)
