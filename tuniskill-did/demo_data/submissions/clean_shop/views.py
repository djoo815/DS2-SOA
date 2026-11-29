from rest_framework import serializers, viewsets

from .models import Order, Product


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = "__all__"


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer


def apply_discount(total, is_loyal, coupon=None):
    if is_loyal and total > 100:
        total = total * 0.9
    if coupon and coupon.startswith("ISG"):
        total = total - 5
    return max(total, 0)


def low_stock(products, threshold=5):
    return [p for p in products if p.stock < threshold]
