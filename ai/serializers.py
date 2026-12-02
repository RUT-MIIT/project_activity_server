from rest_framework import serializers


class GenerateImageSerializer(serializers.Serializer):
    prompt = serializers.CharField(max_length=2048, trim_whitespace=False)
    steps = serializers.IntegerField(min_value=2, max_value=2)

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Ожидается объект JSON.")
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise serializers.ValidationError("Укажите непустой строковый prompt.")
        if type(data.get("steps")) is not int or data["steps"] != 2:
            raise serializers.ValidationError("Поле steps должно быть целым числом 2.")
        return super().to_internal_value(data)


class GeneratedImageSerializer(serializers.Serializer):
    image = serializers.CharField()


class ModelUsageSerializer(serializers.Serializer):
    name = serializers.CharField()
    requests = serializers.IntegerField()
    neurons = serializers.FloatField()


class DailyUsageSerializer(serializers.Serializer):
    date = serializers.DateField()
    used = serializers.FloatField()
    limit = serializers.IntegerField()
    remaining = serializers.FloatField()
    percent = serializers.FloatField()
    requests = serializers.IntegerField()
    averagePerRequest = serializers.FloatField(source="average_per_request")
    models = ModelUsageSerializer(many=True)
