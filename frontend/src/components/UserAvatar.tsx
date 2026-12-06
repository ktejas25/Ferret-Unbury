import React, { useEffect, useState } from 'react';

interface UserAvatarProps {
  fullName?: string | null;
  email?: string | null;
  avatarUrl?: string | null;
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl';
  className?: string;
}

const SIZE_CLASSES: Record<NonNullable<UserAvatarProps['size']>, string> = {
  xs: 'w-6 h-6 text-[10px]',
  sm: 'w-8 h-8 text-xs',
  md: 'w-10 h-10 text-sm',
  lg: 'w-16 h-16 text-xl',
  xl: 'w-20 h-20 text-2xl',
};

function getInitials(fullName?: string | null, email?: string | null): string {
  const name = (fullName || '').trim();
  if (name) {
    const parts = name.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
    }
    return name.slice(0, 2).toUpperCase();
  }
  const mail = (email || '').trim();
  return mail ? mail.slice(0, 2).toUpperCase() : 'FU';
}

export const UserAvatar: React.FC<UserAvatarProps> = ({
  fullName,
  email,
  avatarUrl,
  size = 'sm',
  className = '',
}) => {
  const [imgError, setImgError] = useState(false);

  useEffect(() => {
    setImgError(false);
  }, [avatarUrl]);

  const sizeClass = SIZE_CLASSES[size];
  const initials = getInitials(fullName, email);

  if (avatarUrl && !imgError) {
    return (
      <img
        src={avatarUrl}
        alt={fullName || email || 'User avatar'}
        onError={() => setImgError(true)}
        className={`${sizeClass} rounded-full object-cover border border-violet-500/30 bg-slate-900 shrink-0 ${className}`}
      />
    );
  }

  return (
    <div
      aria-label={fullName || email || 'User avatar'}
      className={`${sizeClass} rounded-full bg-gradient-to-br from-violet-600 via-indigo-600 to-blue-600 text-white font-bold flex items-center justify-center border border-violet-400/30 shadow-inner shrink-0 select-none ${className}`}
    >
      {initials}
    </div>
  );
};
