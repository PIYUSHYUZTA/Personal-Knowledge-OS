import { z } from 'zod'

export const loginSchema = z.object({
  operatorId: z
    .string()
    .min(1, 'Operator ID is required')
    .email('Enter a valid neural designation (email)'),
  accessKey: z
    .string()
    .min(1, 'Access key is required')
    .min(8, 'Access key must be at least 8 characters'),
})

export const registerSchema = z.object({
  email: z
    .string()
    .min(1, 'Email is required')
    .email('Enter a valid email address'),
  username: z
    .string()
    .min(1, 'Username is required')
    .min(3, 'Username must be at least 3 characters')
    .max(150, 'Username must be at most 150 characters'),
  password: z
    .string()
    .min(1, 'Password is required')
    .min(8, 'Password must be at least 8 characters')
    .regex(/[A-Za-z]/, 'Password must contain at least one letter')
    .regex(/[0-9]/, 'Password must contain at least one number'),
  full_name: z
    .string()
    .max(150, 'Full name must be at most 150 characters')
    .optional()
    .or(z.literal('')),
})

export type LoginFormData = z.infer<typeof loginSchema>
export type RegisterFormData = z.infer<typeof registerSchema>
