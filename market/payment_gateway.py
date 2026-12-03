import os
import uuid
from decimal import Decimal


class PaymentGatewayNotConfigured(Exception):
    pass


class PaymentGatewayError(Exception):
    pass


def _sdk():
    shop_id=os.getenv('YOOKASSA_SHOP_ID','').strip()
    secret_key=os.getenv('YOOKASSA_SECRET_KEY','').strip()
    if not shop_id or not secret_key:
        raise PaymentGatewayNotConfigured('Платёжный шлюз ещё не подключён.')
    try:
        from yookassa import Configuration, Payment as YooPayment
        Configuration.account_id=shop_id
        Configuration.secret_key=secret_key
        return YooPayment
    except Exception as exc:
        raise PaymentGatewayError('Не удалось инициализировать платёжный шлюз.') from exc


def create_checkout(payment_record, return_url):
    YooPayment=_sdk()
    if payment_record.provider_id:
        remote=YooPayment.find_one(payment_record.provider_id)
        if getattr(remote,'status',None)=='succeeded':
            return None
        confirmation=getattr(remote,'confirmation',None)
        url=getattr(confirmation,'confirmation_url',None)
        if url:
            return url
    idempotence_key=str(uuid.uuid5(uuid.NAMESPACE_URL,f'trud-vsem-payment-{payment_record.pk}'))
    payload={
        'amount':{'value':f'{Decimal(payment_record.amount):.2f}','currency':'RUB'},
        'capture':True,
        'confirmation':{'type':'redirect','return_url':return_url},
        'description':f'Размещение объявления на платформе «Труд всем» №{payment_record.listing_id}',
        'metadata':{
            'internal_payment_id':str(payment_record.pk),
            'listing_id':str(payment_record.listing_id or ''),
            'user_id':str(payment_record.user_id),
        },
    }
    try:
        remote=YooPayment.create(payload,idempotence_key)
        provider_id=getattr(remote,'id',None)
        confirmation=getattr(remote,'confirmation',None)
        url=getattr(confirmation,'confirmation_url',None)
        if not provider_id or not url:
            raise PaymentGatewayError('Платёжный сервис не вернул ссылку для оплаты.')
        payment_record.provider_id=str(provider_id)
        payment_record.save(update_fields=['provider_id'])
        return url
    except PaymentGatewayError:
        raise
    except Exception as exc:
        raise PaymentGatewayError('Не удалось создать платёж. Попробуйте ещё раз позже.') from exc


def verify_payment(payment_record):
    YooPayment=_sdk()
    if not payment_record.provider_id:
        raise PaymentGatewayError('У платежа пока нет идентификатора провайдера.')
    try:
        remote=YooPayment.find_one(payment_record.provider_id)
        if str(getattr(remote,'id',''))!=str(payment_record.provider_id):
            raise PaymentGatewayError('Идентификатор платежа не совпадает.')
        amount=getattr(remote,'amount',None)
        value=Decimal(str(getattr(amount,'value','0')))
        currency=getattr(amount,'currency',None)
        metadata=getattr(remote,'metadata',{}) or {}
        if value!=Decimal(payment_record.amount) or currency!='RUB':
            raise PaymentGatewayError('Сумма или валюта платежа не совпадает с заказом.')
        if str(metadata.get('internal_payment_id',''))!=str(payment_record.pk):
            raise PaymentGatewayError('Метаданные платежа не совпадают с заказом.')
        return getattr(remote,'status','pending')
    except PaymentGatewayError:
        raise
    except Exception as exc:
        raise PaymentGatewayError('Не удалось проверить платёж у провайдера.') from exc
